-- =====================================================================
-- Orbital Graveyard: analysis queries
-- Group 43: Alexandr Saidov, Jiawen Ruan, Aarush Singh
--
-- Run:  mysql -u root -p orbital_graveyard < sql/queries.sql
--
-- Notes that apply to every query:
--   * Type 'Z' objects are spurious catalog entries (GCAT says no real
--     object ever existed), so they are left out.
--   * Objects still in orbit have no decay date. They never get a made-up
--     lifetime; lifetime stats only use objects that have come down.
--   * space_object.cause_code says what broke each debris piece off
--     (W weapons test, I collision, P leftover propellant, ...). The
--     debris_cause lookup table has GCAT's description for each code.
-- =====================================================================

USE orbital_graveyard;


-- ---------------------------------------------------------------------
-- Q1. Which launch vehicles leave the most debris per launch?
--
-- We count the cataloged debris pieces traced back to each launch, then
-- average over every launch of that rocket. Rockets with fewer than 20
-- launches are left out so a single unlucky flight can't top the list.
-- Two extra columns show whether a rocket's number comes from the rocket
-- itself or from one event: pieces from weapons tests (ASAT) and the
-- share of the rocket's debris that came from its single worst launch.
-- Skills: CTE, LEFT JOIN, multi-table JOIN, GROUP BY + HAVING.
-- ---------------------------------------------------------------------
WITH per_launch AS (
  SELECT l.launch_tag, l.lv_type,
         COUNT(o.jcat) AS debris_n,
         COALESCE(SUM(o.cause_code = 'W'), 0) AS asat_n
  FROM launch l
  LEFT JOIN space_object o
         ON o.launch_tag = l.launch_tag AND o.type_code = 'D'
  GROUP BY l.launch_tag, l.lv_type
)
SELECT lv.lv_name                                   AS launch_vehicle,
       lv.family,
       COUNT(*)                                     AS launches,
       SUM(p.debris_n)                              AS debris_pieces,
       ROUND(SUM(p.debris_n) / COUNT(*), 1)         AS debris_per_launch,
       SUM(p.asat_n)                                AS from_asat_tests,
       ROUND(100 * MAX(p.debris_n) / SUM(p.debris_n), 1) AS pct_from_worst_launch
FROM per_launch p
JOIN launch_vehicle lv ON lv.lv_name = p.lv_type
GROUP BY lv.lv_name, lv.family
HAVING launches >= 20
ORDER BY debris_per_launch DESC
LIMIT 10;


-- ---------------------------------------------------------------------
-- Q2. For each object type and orbit, what share has come back down and
--     what share is still up there?
--
-- This is the right-censoring split. "Reentered" covers natural decay,
-- deliberate deorbits, and objects that came down attached to a parent.
-- "In orbit" covers tracked, lost-but-probably-still-up, and attached
-- objects. "Other" is landed, docked, exploded, left for deep space, etc.
-- Only combinations with at least 200 objects are shown.
-- Skills: 4-table JOIN, conditional aggregation, HAVING.
-- ---------------------------------------------------------------------
SELECT SUBSTRING_INDEX(ot.description, ' (', 1)             AS object_type,
       o.orbit_class,
       COUNT(*)                                             AS objects,
       ROUND(100 * AVG(st.category = 'reentered'), 1)       AS pct_reentered,
       ROUND(100 * AVG(st.category = 'in_orbit'), 1)        AS pct_in_orbit,
       ROUND(100 * AVG(st.category = 'other'), 1)           AS pct_other
FROM space_object o
JOIN object_type   ot ON ot.type_code   = o.type_code
JOIN object_status st ON st.status_code = o.status_code
JOIN orbit_class   oc ON oc.orbit_class = o.orbit_class
WHERE o.type_code <> 'Z'
GROUP BY ot.description, o.type_code, o.orbit_class
HAVING objects >= 200
ORDER BY o.type_code, pct_in_orbit DESC;


-- ---------------------------------------------------------------------
-- Q3. How has the lifetime of rocket bodies that came back down changed
--     by decade of launch?
--
-- MySQL has no MEDIAN(), so we number each decade's lifetimes in order
-- with ROW_NUMBER() and pick the middle one (or average the middle two).
-- The same trick gives the 90th percentile, which shows the long tail.
-- Lifetimes come from our stored function orbital_lifetime_years().
-- pct_reentered shows how much of each decade has actually come down:
-- recent decades are biased toward short lifetimes because the long-lived
-- stages from those years are still up (right-censoring).
-- The 1950s row has only 4 reentered stages, so it isn't meaningful.
-- Skills: stored function, window functions (ROW_NUMBER, COUNT OVER),
-- CTEs, JOIN of two aggregates.
-- ---------------------------------------------------------------------
WITH rocket_bodies AS (
  SELECT FLOOR(YEAR(o.launch_date) / 10) * 10                    AS decade,
         st.category,
         orbital_lifetime_years(o.launch_date, o.decay_date)    AS life_years
  FROM space_object o
  JOIN object_status st ON st.status_code = o.status_code
  WHERE o.type_code = 'R' AND o.launch_date IS NOT NULL
),
ranked AS (
  SELECT decade, life_years,
         ROW_NUMBER() OVER (PARTITION BY decade ORDER BY life_years) AS rn,
         COUNT(*)     OVER (PARTITION BY decade)                     AS n
  FROM rocket_bodies
  WHERE category = 'reentered' AND life_years IS NOT NULL
),
totals AS (
  SELECT decade, COUNT(*) AS launched
  FROM rocket_bodies
  GROUP BY decade
)
SELECT r.decade,
       t.launched                                                AS rocket_bodies,
       r.n                                                       AS reentered,
       ROUND(100 * r.n / t.launched, 1)                          AS pct_reentered,
       ROUND(365.25 * AVG(CASE WHEN r.rn IN (FLOOR((r.n + 1) / 2), CEIL((r.n + 1) / 2))
                               THEN r.life_years END))           AS median_days,
       ROUND(MAX(CASE WHEN r.rn = CEIL(0.9 * r.n) THEN r.life_years END), 1)
                                                                 AS p90_years
FROM ranked r
JOIN totals t ON t.decade = r.decade
GROUP BY r.decade, t.launched, r.n
ORDER BY r.decade;


-- ---------------------------------------------------------------------
-- Q4. Which single launches produced far more debris than usual for
--     their rocket, and what caused it?
--
-- A correlated subquery compares each launch to the average of the SAME
-- rocket's OTHER launches (the launch being tested is left out, so a
-- huge event can't inflate its own baseline). We keep launches with 100+
-- pieces and more than 5x that baseline, for rockets with at least 10
-- launches. Then we name the object the debris came from (the most
-- common debris name) and the most common GCAT breakup cause among its
-- pieces, using the debris_cause lookup table.
-- Skills: CTE, correlated subqueries in WHERE and SELECT, lookup JOIN.
-- ---------------------------------------------------------------------
WITH per_launch AS (
  SELECT l.launch_tag, l.lv_type, l.launch_date, COUNT(o.jcat) AS debris_n
  FROM launch l
  LEFT JOIN space_object o
         ON o.launch_tag = l.launch_tag AND o.type_code = 'D'
  GROUP BY l.launch_tag, l.lv_type, l.launch_date
)
SELECT p.launch_tag,
       p.launch_date,
       p.lv_type                                             AS launch_vehicle,
       p.debris_n                                            AS debris_pieces,
       ROUND((SELECT AVG(p2.debris_n) FROM per_launch p2
               WHERE p2.lv_type = p.lv_type
                 AND p2.launch_tag <> p.launch_tag), 1)      AS other_launches_avg,
       (SELECT REPLACE(d.name, 'deb ', '') FROM space_object d
         WHERE d.launch_tag = p.launch_tag AND d.type_code = 'D'
         GROUP BY d.name ORDER BY COUNT(*) DESC LIMIT 1)     AS broke_up,
       (SELECT dc.label
         FROM space_object d
         JOIN debris_cause dc ON dc.cause_code = d.cause_code
         WHERE d.launch_tag = p.launch_tag
         GROUP BY dc.cause_code, dc.label
         ORDER BY COUNT(*) DESC LIMIT 1)                     AS main_cause
FROM per_launch p
WHERE p.debris_n >= 100
  AND p.debris_n > 5 * (SELECT AVG(p2.debris_n) FROM per_launch p2
                         WHERE p2.lv_type = p.lv_type
                           AND p2.launch_tag <> p.launch_tag)
  AND (SELECT COUNT(*) FROM per_launch p2 WHERE p2.lv_type = p.lv_type) >= 10
ORDER BY p.debris_n DESC
LIMIT 15;


-- ---------------------------------------------------------------------
-- Q5. Within each country, which operators own the most long-lived debris
--     that is still in orbit?
--
-- "Long-lived" means the piece was CREATED 25+ years ago and is still
-- up. 25 years was the international guideline for clearing orbit after
-- a mission, so these pieces have already outlasted it. We measure age
-- from sep_date (GCAT's SDate, the breakup date), not launch_date,
-- because for debris launch_date is the parent's launch: Fengyun-1C
-- launched in 1999 but only broke up in 2007. A naive filter on
-- launch_date would give China 2,504, almost all Fengyun-1C pieces
-- created in 2007.
--
-- Debris is owned by whoever owned the object it broke off from. RANK()
-- restarts at 1 for each country; we show the top 3 operators for the 5
-- countries with the most such debris. China only has 2 operators with
-- such debris, so it shows 2 rows. GCAT records the USSR and Russia as
-- separate countries, so we keep them apart. Combined, USSR + Russia
-- have 927 + 800 = 1,727 pieces, still second to the US (2,202).
-- Skills: window functions (RANK, SUM OVER), PARTITION BY, multi-table
-- JOIN, derived tables.
-- ---------------------------------------------------------------------
WITH old_debris AS (
  SELECT o.state_code, o.owner_code, COUNT(*) AS pieces
  FROM space_object o
  JOIN object_status st ON st.status_code = o.status_code
  WHERE o.type_code = 'D'
    AND st.category = 'in_orbit'
    -- fixed cutoff: 25 years before our data snapshot (2026-11-30), so the
    -- output doesn't drift depending on the day the query is run
    AND o.sep_date <= '2001-11-30'
  GROUP BY o.state_code, o.owner_code
),
ranked AS (
  SELECT d.*,
         RANK() OVER (PARTITION BY d.state_code ORDER BY d.pieces DESC) AS rank_in_country,
         SUM(d.pieces) OVER (PARTITION BY d.state_code)                 AS country_total
  FROM old_debris d
)
SELECT country.name                      AS country,
       r.country_total,
       r.rank_in_country,
       r.owner_code,
       owner.name                        AS operator,
       r.pieces
FROM ranked r
JOIN organization country ON country.org_code = r.state_code
JOIN organization owner   ON owner.org_code   = r.owner_code
WHERE r.rank_in_country <= 3
  AND r.state_code IN (SELECT state_code FROM (
        SELECT state_code FROM old_debris GROUP BY state_code
        ORDER BY SUM(pieces) DESC LIMIT 5) top5)
ORDER BY r.country_total DESC, r.rank_in_country;


-- ---------------------------------------------------------------------
-- Q6. Where do GCAT and CelesTrak disagree on object type or decay date?
--
-- Both catalogs track the same objects (joined on catalog number, since
-- old COSPAR formats don't match). Part 1 compares types: CelesTrak has
-- no "component" category, so GCAT components mostly show up as debris
-- there. Part 2 compares decay dates, only for objects GCAT says came back
-- down (for docked or transferred objects GCAT's date isn't a reentry).
-- gcat_vague_dates counts rows whose GCAT decay date is uncertain (often
-- year-only, which we store as Jan 1), so those mismatches may just be
-- imprecision rather than a real disagreement. Type rows have no dates.
-- The example for each decay bucket is picked with ROW_NUMBER(): first an
-- impossible date (GCAT says it came down before the piece even existed),
-- then a precise GCAT date, then the lowest catalog ID.
-- Skills: cross-source JOIN, CASE classification, ROW_NUMBER(), UNION ALL.
-- ---------------------------------------------------------------------
SELECT 'Type' AS check_type, kind, COUNT(*) AS objects,
       NULL AS gcat_vague_dates, MIN(example) AS example
FROM (
  SELECT CONCAT('GCAT ', SUBSTRING_INDEX(ot.description, ' (', 1),
                ' -> CelesTrak ', c.object_type) AS kind,
         CONCAT(o.jcat, ' ', o.name) AS example
  FROM celestrak_object c
  JOIN space_object o  ON o.jcat = c.jcat
  JOIN object_type  ot ON ot.type_code = o.type_code
  WHERE o.type_code <> 'Z'
    AND NOT ((o.type_code = 'P' AND c.object_type = 'PAY')
          OR (o.type_code = 'R' AND c.object_type = 'R/B')
          OR (o.type_code = 'D' AND c.object_type = 'DEB'))
) t
GROUP BY kind
HAVING objects >= 20

UNION ALL

SELECT 'Decay' AS check_type, kind, COUNT(*) AS objects,
       SUM(decay_date_uncertain = 1) AS gcat_vague_dates,
       MAX(CASE WHEN pick = 1 THEN example END) AS example
FROM (
  SELECT d.*,
         ROW_NUMBER() OVER (PARTITION BY kind
                            ORDER BY impossible_date DESC,
                                     decay_date_uncertain, jcat) AS pick
  FROM (
    SELECT CASE
             WHEN st.category = 'reentered' AND c.decay_date IS NULL
               THEN 'GCAT reentered, CelesTrak has no decay date'
             WHEN st.category = 'in_orbit' AND c.decay_date IS NOT NULL
               THEN 'GCAT in orbit, CelesTrak decayed'
             WHEN st.category = 'reentered'
                  AND ABS(DATEDIFF(o.decay_date, c.decay_date)) > 365
               THEN 'Both reentered, dates differ > 1 year'
             WHEN st.category = 'reentered'
                  AND ABS(DATEDIFF(o.decay_date, c.decay_date)) > 30
               THEN 'Both reentered, dates differ 31 to 365 days'
             WHEN st.category = 'reentered'
                  AND ABS(DATEDIFF(o.decay_date, c.decay_date)) > 1
               THEN 'Both reentered, dates differ 2 to 30 days'
           END AS kind,
           CONCAT(o.jcat, ' ', o.name, ' (', COALESCE(o.decay_date, '-'), ' vs ',
                  COALESCE(c.decay_date, '-'), ')') AS example,
           o.decay_date_uncertain,
           o.jcat,
           COALESCE(o.decay_date < o.sep_date, 0) AS impossible_date
    FROM celestrak_object c
    JOIN space_object  o  ON o.jcat = c.jcat
    JOIN object_status st ON st.status_code = o.status_code
    WHERE o.type_code <> 'Z'
  ) d
  WHERE kind IS NOT NULL
) ranked
GROUP BY kind
ORDER BY check_type DESC, objects DESC;
