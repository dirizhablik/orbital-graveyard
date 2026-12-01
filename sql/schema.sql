-- =====================================================================
-- Orbital Graveyard: schema
-- Introduction to Databases, Prof. Rachlin
--
-- 10 tables:
--   organization      owners, manufacturers, launch agencies, countries
--                     (self-referencing parent_code for org hierarchies)
--   launch_site       where launches happen
--   launch_vehicle    rocket types
--   launch            one row per orbital or deep space launch
--   object_type       lookup: P payload, R rocket stage, C component, D debris
--   object_status     lookup: status code -> reentered / in_orbit / other
--   orbit_class       lookup: LEO, GEO, etc.
--   debris_cause      lookup: what broke a debris piece off (GCAT cause code)
--   space_object      every cataloged object (GCAT)
--   celestrak_object  CelesTrak SATCAT, used to cross-check GCAT
--
-- Run:  mysql -u root -p < sql/schema.sql
-- =====================================================================

DROP DATABASE IF EXISTS orbital_graveyard;
CREATE DATABASE orbital_graveyard
  CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;
USE orbital_graveyard;

-- ---------------------------------------------------------------------
-- Reference tables
-- ---------------------------------------------------------------------

CREATE TABLE organization (
  org_code     VARCHAR(64)  NOT NULL,
  name         VARCHAR(255),
  short_name   VARCHAR(255),
  state_code   VARCHAR(64),
  org_type     VARCHAR(64),
  org_class    VARCHAR(16),
  parent_code  VARCHAR(64),
  location     VARCHAR(255),
  latitude     DOUBLE,
  longitude    DOUBLE,
  PRIMARY KEY (org_code),
  CONSTRAINT fk_org_parent FOREIGN KEY (parent_code)
    REFERENCES organization (org_code)
);

CREATE TABLE launch_site (
  site_code   VARCHAR(64)  NOT NULL,
  name        VARCHAR(255),
  short_name  VARCHAR(255),
  state_code  VARCHAR(64),
  site_type   VARCHAR(64),
  location    VARCHAR(255),
  latitude    DOUBLE,
  longitude   DOUBLE,
  PRIMARY KEY (site_code)
);

CREATE TABLE launch_vehicle (
  lv_name            VARCHAR(128) NOT NULL,
  family             VARCHAR(128),
  manufacturer_code  VARCHAR(64),
  lv_class           VARCHAR(16),
  min_stages         TINYINT,
  max_stages         TINYINT,
  launch_mass        DOUBLE,
  leo_capacity       DOUBLE,
  gto_capacity       DOUBLE,
  PRIMARY KEY (lv_name),
  CONSTRAINT fk_lv_manufacturer FOREIGN KEY (manufacturer_code)
    REFERENCES organization (org_code)
);

CREATE TABLE object_type (
  type_code    CHAR(1)      NOT NULL,
  description  VARCHAR(255) NOT NULL,
  PRIMARY KEY (type_code)
);

CREATE TABLE object_status (
  status_code  VARCHAR(8)   NOT NULL,
  description  VARCHAR(255) NOT NULL,
  category     ENUM('reentered', 'in_orbit', 'other') NOT NULL,
  PRIMARY KEY (status_code)
);

CREATE TABLE orbit_class (
  orbit_class  VARCHAR(16)  NOT NULL,
  description  VARCHAR(255) NOT NULL,
  PRIMARY KEY (orbit_class)
);

CREATE TABLE debris_cause (
  cause_code   CHAR(1)      NOT NULL,
  label        VARCHAR(64)  NOT NULL,   -- short name for query output
  description  VARCHAR(255) NOT NULL,   -- GCAT's own wording
  deliberate   TINYINT(1)   NOT NULL,   -- 1 = broken up on purpose
  PRIMARY KEY (cause_code)
);

-- ---------------------------------------------------------------------
-- Core tables
-- ---------------------------------------------------------------------

CREATE TABLE launch (
  launch_tag             VARCHAR(32)  NOT NULL,   -- COSPAR launch designation
  launch_date            DATE,
  launch_date_uncertain  TINYINT(1),
  lv_type                VARCHAR(128),
  lv_variant             VARCHAR(128),
  flight_id              VARCHAR(255),
  mission                VARCHAR(255),
  site_code              VARCHAR(64),
  launch_pad             VARCHAR(64),
  agency_code            VARCHAR(64),
  launch_code            VARCHAR(8),             -- O = orbital, D = deep space
  success                TINYINT(1),             -- 1 success, 0 failure, NULL unknown
  category               VARCHAR(128),
  PRIMARY KEY (launch_tag),
  INDEX idx_launch_date (launch_date),
  CONSTRAINT fk_launch_vehicle FOREIGN KEY (lv_type)
    REFERENCES launch_vehicle (lv_name),
  CONSTRAINT fk_launch_site FOREIGN KEY (site_code)
    REFERENCES launch_site (site_code),
  CONSTRAINT fk_launch_agency FOREIGN KEY (agency_code)
    REFERENCES organization (org_code)
);

CREATE TABLE space_object (
  jcat                   VARCHAR(16)  NOT NULL,   -- GCAT unique ID
  satcat_no              INT,                     -- US catalog / NORAD number
  launch_tag             VARCHAR(32),
  piece                  VARCHAR(32),
  name                   VARCHAR(255),
  type_code              CHAR(1),
  subtype                VARCHAR(32),
  status_code            VARCHAR(8),
  launch_date            DATE,
  launch_date_uncertain  TINYINT(1),
  sep_date               DATE,                    -- GCAT SDate: separation/breakup date (for debris, when it was created)
  sep_date_uncertain     TINYINT(1),
  decay_date             DATE,                    -- end of current phase; NULL while still in orbit (except N = rename date)
  decay_date_uncertain   TINYINT(1),
  owner_code             VARCHAR(64),
  state_code             VARCHAR(64),
  manufacturer_code      VARCHAR(64),
  bus                    VARCHAR(128),
  mass_kg                DOUBLE,
  mass_estimated         TINYINT(1),
  dry_mass_kg            DOUBLE,
  span_m                 DOUBLE,
  shape                  VARCHAR(128),
  perigee_km             DOUBLE,
  apogee_km              DOUBLE,
  inclination_deg        DOUBLE,
  orbit_class            VARCHAR(16),
  op_orbit               VARCHAR(32),
  cause_code             CHAR(1),                 -- debris only, NULL otherwise
  PRIMARY KEY (jcat),
  INDEX idx_satcat_no (satcat_no),
  INDEX idx_decay_date (decay_date),
  CONSTRAINT fk_object_launch FOREIGN KEY (launch_tag)
    REFERENCES launch (launch_tag),
  CONSTRAINT fk_object_type FOREIGN KEY (type_code)
    REFERENCES object_type (type_code),
  CONSTRAINT fk_object_status FOREIGN KEY (status_code)
    REFERENCES object_status (status_code),
  CONSTRAINT fk_object_orbit FOREIGN KEY (orbit_class)
    REFERENCES orbit_class (orbit_class),
  CONSTRAINT fk_object_owner FOREIGN KEY (owner_code)
    REFERENCES organization (org_code),
  CONSTRAINT fk_object_state FOREIGN KEY (state_code)
    REFERENCES organization (org_code),
  CONSTRAINT fk_object_manufacturer FOREIGN KEY (manufacturer_code)
    REFERENCES organization (org_code),
  CONSTRAINT fk_object_cause FOREIGN KEY (cause_code)
    REFERENCES debris_cause (cause_code)
);

CREATE TABLE celestrak_object (
  norad_id         INT          NOT NULL,
  cospar_id        VARCHAR(16),
  name             VARCHAR(255),
  object_type      VARCHAR(8),               -- PAY, R/B, DEB, UNK
  ops_status       VARCHAR(4),
  owner            VARCHAR(16),
  launch_date      DATE,
  decay_date       DATE,
  period_min       DOUBLE,
  inclination_deg  DOUBLE,
  apogee_km        DOUBLE,
  perigee_km       DOUBLE,
  rcs_m2           DOUBLE,
  orbit_center     VARCHAR(16),
  jcat             VARCHAR(16),              -- link to GCAT, NULL if no unique match
  PRIMARY KEY (norad_id),
  UNIQUE KEY uq_celestrak_jcat (jcat),
  CONSTRAINT fk_celestrak_object FOREIGN KEY (jcat)
    REFERENCES space_object (jcat)
);

-- ---------------------------------------------------------------------
-- Stored function: orbital lifetime in years.
-- Returns NULL if either date is missing or the dates are out of order,
-- so the 2 bad-date rows drop out of lifetime stats automatically.
-- ---------------------------------------------------------------------

DELIMITER //
CREATE FUNCTION orbital_lifetime_years(p_launch DATE, p_decay DATE)
RETURNS DECIMAL(10,3)
DETERMINISTIC
NO SQL
BEGIN
  IF p_launch IS NULL OR p_decay IS NULL OR p_decay < p_launch THEN
    RETURN NULL;
  END IF;
  -- explicit ROUND so MySQL doesn't emit a truncation note on every call
  RETURN ROUND(DATEDIFF(p_decay, p_launch) / 365.25, 3);
END //
DELIMITER ;
