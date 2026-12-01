-- =====================================================================
-- Orbital Graveyard: load the cleaned CSVs from data/clean/
--
-- Run from the project root (paths below are relative to it):
--   cd ~/orbital-graveyard
--   mysql -u root -p --local-infile=1 orbital_graveyard < sql/load.sql
--
-- FK checks are off during the load because organization references
-- itself (parent_code) and rows are not sorted parent-first. clean.py
-- already resolved every FK, and the checks at the bottom prove it.
-- =====================================================================

SET FOREIGN_KEY_CHECKS = 0;

LOAD DATA LOCAL INFILE 'data/clean/organization.csv' INTO TABLE organization
  FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n'
  IGNORE 1 LINES;
SHOW WARNINGS LIMIT 5;

LOAD DATA LOCAL INFILE 'data/clean/launch_site.csv' INTO TABLE launch_site
  FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n'
  IGNORE 1 LINES;
SHOW WARNINGS LIMIT 5;

LOAD DATA LOCAL INFILE 'data/clean/launch_vehicle.csv' INTO TABLE launch_vehicle
  FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n'
  IGNORE 1 LINES;
SHOW WARNINGS LIMIT 5;

LOAD DATA LOCAL INFILE 'data/clean/object_type.csv' INTO TABLE object_type
  FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n'
  IGNORE 1 LINES;
SHOW WARNINGS LIMIT 5;

LOAD DATA LOCAL INFILE 'data/clean/object_status.csv' INTO TABLE object_status
  FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n'
  IGNORE 1 LINES;
SHOW WARNINGS LIMIT 5;

LOAD DATA LOCAL INFILE 'data/clean/orbit_class.csv' INTO TABLE orbit_class
  FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n'
  IGNORE 1 LINES;
SHOW WARNINGS LIMIT 5;

LOAD DATA LOCAL INFILE 'data/clean/launch.csv' INTO TABLE launch
  FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n'
  IGNORE 1 LINES;
SHOW WARNINGS LIMIT 5;

LOAD DATA LOCAL INFILE 'data/clean/debris_cause.csv' INTO TABLE debris_cause
  FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n'
  IGNORE 1 LINES;
SHOW WARNINGS LIMIT 5;

LOAD DATA LOCAL INFILE 'data/clean/space_object.csv' INTO TABLE space_object
  FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n'
  IGNORE 1 LINES;
SHOW WARNINGS LIMIT 5;

LOAD DATA LOCAL INFILE 'data/clean/celestrak_object.csv' INTO TABLE celestrak_object
  FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n'
  IGNORE 1 LINES;
SHOW WARNINGS LIMIT 5;

SET FOREIGN_KEY_CHECKS = 1;

-- ---------------------------------------------------------------------
-- Verification: row counts (compare with clean.py output)
-- ---------------------------------------------------------------------
SELECT 'organization' AS tbl, COUNT(*) AS n FROM organization
UNION ALL SELECT 'launch_site', COUNT(*) FROM launch_site
UNION ALL SELECT 'launch_vehicle', COUNT(*) FROM launch_vehicle
UNION ALL SELECT 'launch', COUNT(*) FROM launch
UNION ALL SELECT 'object_type', COUNT(*) FROM object_type
UNION ALL SELECT 'object_status', COUNT(*) FROM object_status
UNION ALL SELECT 'orbit_class', COUNT(*) FROM orbit_class
UNION ALL SELECT 'debris_cause', COUNT(*) FROM debris_cause
UNION ALL SELECT 'space_object', COUNT(*) FROM space_object
UNION ALL SELECT 'celestrak_object', COUNT(*) FROM celestrak_object;

-- ---------------------------------------------------------------------
-- Verification: every FK resolves (all of these should be 0)
-- ---------------------------------------------------------------------
SELECT 'org.parent_code' AS fk, COUNT(*) AS orphans
  FROM organization c LEFT JOIN organization p ON c.parent_code = p.org_code
  WHERE c.parent_code IS NOT NULL AND p.org_code IS NULL
UNION ALL SELECT 'lv.manufacturer_code', COUNT(*)
  FROM launch_vehicle v LEFT JOIN organization o ON v.manufacturer_code = o.org_code
  WHERE v.manufacturer_code IS NOT NULL AND o.org_code IS NULL
UNION ALL SELECT 'launch.lv_type', COUNT(*)
  FROM launch l LEFT JOIN launch_vehicle v ON l.lv_type = v.lv_name
  WHERE l.lv_type IS NOT NULL AND v.lv_name IS NULL
UNION ALL SELECT 'launch.site_code', COUNT(*)
  FROM launch l LEFT JOIN launch_site s ON l.site_code = s.site_code
  WHERE l.site_code IS NOT NULL AND s.site_code IS NULL
UNION ALL SELECT 'launch.agency_code', COUNT(*)
  FROM launch l LEFT JOIN organization o ON l.agency_code = o.org_code
  WHERE l.agency_code IS NOT NULL AND o.org_code IS NULL
UNION ALL SELECT 'object.launch_tag', COUNT(*)
  FROM space_object s LEFT JOIN launch l ON s.launch_tag = l.launch_tag
  WHERE s.launch_tag IS NOT NULL AND l.launch_tag IS NULL
UNION ALL SELECT 'object.type_code', COUNT(*)
  FROM space_object s LEFT JOIN object_type t ON s.type_code = t.type_code
  WHERE s.type_code IS NOT NULL AND t.type_code IS NULL
UNION ALL SELECT 'object.status_code', COUNT(*)
  FROM space_object s LEFT JOIN object_status t ON s.status_code = t.status_code
  WHERE s.status_code IS NOT NULL AND t.status_code IS NULL
UNION ALL SELECT 'object.orbit_class', COUNT(*)
  FROM space_object s LEFT JOIN orbit_class t ON s.orbit_class = t.orbit_class
  WHERE s.orbit_class IS NOT NULL AND t.orbit_class IS NULL
UNION ALL SELECT 'object.owner_code', COUNT(*)
  FROM space_object s LEFT JOIN organization o ON s.owner_code = o.org_code
  WHERE s.owner_code IS NOT NULL AND o.org_code IS NULL
UNION ALL SELECT 'object.state_code', COUNT(*)
  FROM space_object s LEFT JOIN organization o ON s.state_code = o.org_code
  WHERE s.state_code IS NOT NULL AND o.org_code IS NULL
UNION ALL SELECT 'object.manufacturer_code', COUNT(*)
  FROM space_object s LEFT JOIN organization o ON s.manufacturer_code = o.org_code
  WHERE s.manufacturer_code IS NOT NULL AND o.org_code IS NULL
UNION ALL SELECT 'object.cause_code', COUNT(*)
  FROM space_object s LEFT JOIN debris_cause d ON s.cause_code = d.cause_code
  WHERE s.cause_code IS NOT NULL AND d.cause_code IS NULL
UNION ALL SELECT 'celestrak.jcat', COUNT(*)
  FROM celestrak_object c LEFT JOIN space_object s ON c.jcat = s.jcat
  WHERE c.jcat IS NOT NULL AND s.jcat IS NULL;

-- Quick sanity check that the stored function works
SELECT name, launch_date, decay_date,
       orbital_lifetime_years(launch_date, decay_date) AS lifetime_years
FROM space_object
WHERE decay_date IS NOT NULL
ORDER BY launch_date
LIMIT 3;
