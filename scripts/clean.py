#!/usr/bin/env python3
"""
clean.py: Orbital Graveyard data cleaning step.

Reads the raw GCAT and CelesTrak files in data/raw/ and writes one clean CSV
per database table into data/clean/. Run it from anywhere:

    python3 scripts/clean.py

Design notes
- GCAT TSVs have a '#'-prefixed header, a '# Updated ...' comment line, and
  space-padded values. load_gcat() handles all three.
- In GCAT, '-' and empty strings mean "no value", so they become NULL.
- GCAT dates are "vague dates" (e.g. '1957 Dec  1 1000?'). We keep the
  calendar date and store a separate *_uncertain flag when the source marks
  the date with '?' or only gives a month or a year.
- Output CSVs write NULL as \\N so MySQL LOAD DATA reads real NULLs.
- Foreign keys that point at codes missing from the parent table are set to
  NULL (and counted in the report). Launch vehicles are the exception: they
  get stub rows so no launch loses its vehicle, since debris-per-vehicle is a
  core question of the project.
- GCAT and CelesTrak are linked on the US catalog number (GCAT 'Satcat' vs
  CelesTrak 'NORAD_CAT_ID'), not COSPAR IDs, because GCAT uses the old
  pre-1963 designation format (e.g. '1957 ALP') and CelesTrak does not.
"""

import csv
import re
import sys
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
CLEAN = ROOT / "data" / "clean"

REPORT = []


def note(msg):
    REPORT.append(msg)


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------

def load_gcat(filename):
    """Load a GCAT TSV: fix the '#' header, drop comment lines, strip padding,
    and turn '-' / '' into NULL."""
    path = RAW / filename
    if not path.exists():
        sys.exit(f"Missing {path}. Download it into data/raw/ first.")
    df = pd.read_csv(
        path,
        sep="\t",
        dtype=str,
        quoting=csv.QUOTE_NONE,   # names can contain quote characters
        keep_default_na=False,    # keep codes like 'NA' as text
        encoding="utf-8",
        encoding_errors="replace",
        on_bad_lines="warn",
    )
    df.columns = [c.strip().lstrip("#").strip() for c in df.columns]
    first = df.columns[0]
    df = df[~df[first].fillna("").str.startswith("#")].copy()
    df = df.apply(lambda c: c.str.strip())
    df = df.mask(df.isin(["", "-"]))
    return df.reset_index(drop=True)


def pick(df, *names, required=True):
    """Return the first column name in `names` that exists in df."""
    for n in names:
        if n in df.columns:
            return n
    if required:
        sys.exit(f"None of {names} found. Columns are: {list(df.columns)}")
    return None


def col(df, *names, required=False):
    """Return a column as a Series, or an all-NULL Series if it is optional
    and missing."""
    n = pick(df, *names, required=required)
    if n is None:
        return pd.Series([None] * len(df), index=df.index, dtype=object)
    return df[n]


def num(s):
    # GCAT writes 'Inf' as the apogee of escape trajectories (e.g. Venera,
    # Ranger). MySQL DOUBLE cannot hold infinity, so store NULL instead; the
    # escape is still recorded in orbit_class / op_orbit.
    return pd.to_numeric(s, errors="coerce").replace([float("inf"), float("-inf")], pd.NA)


def as_int(s):
    return pd.to_numeric(s, errors="coerce").astype("Int64")


MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}
DATE_RE = re.compile(r"^(\d{4})(?:\s+([A-Za-z]{3}))?(?:\s+(\d{1,2})\b)?")


def parse_vague_date(value):
    """'1957 Dec  1 1000?' -> ('1957-12-01', True).
    Month-only or year-only dates become the 1st of the month / Jan 1st and
    are flagged uncertain."""
    if not isinstance(value, str):
        return None, None
    s = value.strip()
    m = DATE_RE.match(s)
    if not m:
        return None, None
    year = int(m.group(1))
    month = MONTHS.get(m.group(2).title()) if m.group(2) else None
    uncertain = "?" in s
    if month is None:
        month, day, uncertain = 1, 1, True
    elif m.group(3) is None:
        day, uncertain = 1, True
    else:
        day = int(m.group(3))
    try:
        return date(year, month, day).isoformat(), uncertain
    except ValueError:
        return None, None


def split_dates(series):
    parsed = [parse_vague_date(v) for v in series]
    dates = pd.Series([p[0] for p in parsed], index=series.index, dtype=object)
    flags = pd.Series([None if p[1] is None else int(p[1]) for p in parsed],
                      index=series.index, dtype="Int64")
    unparsed = series.notna() & dates.isna()
    if unparsed.any():
        examples = ", ".join(series[unparsed].astype(str).unique()[:5])
        note(f"date parsing: {unparsed.sum()} values in '{series.name}' "
             f"could not be parsed, set to NULL (e.g. {examples})")
    return dates, flags


def resolve_code(value, valid):
    """GCAT writes uncertain codes as 'ABC?' and joint codes as 'ABC/DEF'.
    Try the code as is, then without '?', then each part of 'A/B' in order."""
    if value in valid:
        return value
    v = value.rstrip("?")
    if v in valid:
        return v
    for part in v.split("/"):
        part = part.strip().rstrip("?")
        if part in valid:
            return part
    return None


def null_orphans(df, column, valid, label):
    """Resolve FK codes against the parent table; set the rest to NULL."""
    bad = df[column].notna() & ~df[column].isin(valid)
    if not bad.any():
        return df
    original = df.loc[bad, column].copy()
    resolved = original.map(lambda v: resolve_code(v, valid))
    df.loc[bad, column] = resolved
    fixed = resolved.notna().sum()
    if fixed:
        note(f"{label}: {fixed:,} codes resolved by stripping '?' or "
             f"splitting 'A/B' codes")
    lost = resolved.isna()
    if lost.any():
        examples = ", ".join(sorted(original[lost].astype(str).unique())[:8])
        note(f"{label}: {lost.sum():,} values not found in parent table, "
             f"set to NULL (e.g. {examples})")
    return df


def dedupe(df, key, label):
    df = df[df[key].notna()]
    dups = df[key].duplicated().sum()
    if dups:
        note(f"{label}: dropped {dups:,} duplicate {key} rows (kept first)")
    return df.drop_duplicates(key).reset_index(drop=True)


def write(df, name):
    out = CLEAN / f"{name}.csv"
    df.to_csv(out, index=False, na_rep="\\N")
    print(f"  {name:<18} {len(df):>8,} rows  ->  {out.relative_to(ROOT)}")


# ---------------------------------------------------------------------------
# Table builders
# ---------------------------------------------------------------------------

def build_organizations():
    raw = load_gcat("orgs.tsv")
    org = pd.DataFrame({
        "org_code": col(raw, "Code", required=True),
        "name": col(raw, "EName").fillna(col(raw, "Name")),
        "short_name": col(raw, "ShortEName").fillna(col(raw, "ShortName")),
        "state_code": col(raw, "StateCode"),
        "org_type": col(raw, "Type"),
        "org_class": col(raw, "Class"),
        "parent_code": col(raw, "Parent"),
        "location": col(raw, "Location"),
        "latitude": num(col(raw, "Latitude")),
        "longitude": num(col(raw, "Longitude")),
    })
    org = dedupe(org, "org_code", "organization")
    org.loc[org["parent_code"] == org["org_code"], "parent_code"] = None
    org = null_orphans(org, "parent_code", set(org["org_code"]),
                       "organization.parent_code")
    return org


def build_sites():
    raw = load_gcat("sites.tsv")
    site = pd.DataFrame({
        "site_code": col(raw, "Site", required=True),
        "name": col(raw, "EName").fillna(col(raw, "Name")),
        "short_name": col(raw, "ShortEName").fillna(col(raw, "ShortName")),
        "state_code": col(raw, "StateCode"),
        "site_type": col(raw, "Type"),
        "location": col(raw, "Location"),
        "latitude": num(col(raw, "Latitude")),
        "longitude": num(col(raw, "Longitude")),
    })
    return dedupe(site, "site_code", "launch_site")


def build_vehicles(org_codes):
    raw = load_gcat("lv.tsv")
    lv = pd.DataFrame({
        "lv_name": col(raw, "LV_Name", required=True),
        "family": col(raw, "LV_Family"),
        "manufacturer_code": col(raw, "LV_Manufacturer"),
        "lv_class": col(raw, "Class"),
        "min_stages": as_int(col(raw, "LV_Min_Stage")),
        "max_stages": as_int(col(raw, "LV_Max_Stage")),
        "launch_mass": num(col(raw, "Launch_Mass")),
        "leo_capacity": num(col(raw, "LEO_Capacity")),
        "gto_capacity": num(col(raw, "GTO_Capacity")),
    })
    # lv.tsv has one row per variant; we keep one row per vehicle name and
    # store the variant on each launch instead.
    lv = dedupe(lv, "lv_name", "launch_vehicle (variants collapsed)")
    lv = null_orphans(lv, "manufacturer_code", org_codes,
                      "launch_vehicle.manufacturer_code")
    return lv


def build_launches(site_codes, org_codes):
    raw = load_gcat("launch.tsv")
    code_col = pick(raw, "LaunchCode", "Launch_Code")
    total = len(raw)
    raw = raw[raw[code_col].fillna("").str.startswith(("O", "D"))].copy()
    note(f"launch: kept {len(raw):,} orbital launches out of {total:,} rows "
         f"(LaunchCode starts with 'O' orbital or 'D' deep space)")

    dates, unc = split_dates(col(raw, "Launch_Date", required=True))
    outcome = raw[code_col].str[1:2].map({"S": 1, "F": 0})

    launch = pd.DataFrame({
        "launch_tag": col(raw, "Launch_Tag", required=True),
        "launch_date": dates,
        "launch_date_uncertain": unc,
        "lv_type": col(raw, "LV_Type"),
        "lv_variant": col(raw, "Variant"),
        "flight_id": col(raw, "Flight_ID"),
        "mission": col(raw, "Mission"),
        "site_code": col(raw, "Launch_Site"),
        "launch_pad": col(raw, "Launch_Pad"),
        "agency_code": col(raw, "Agency"),
        "launch_code": raw[code_col],
        "success": outcome.astype("Int64"),
        "category": col(raw, "Category"),
    })
    launch = dedupe(launch, "launch_tag", "launch")
    launch = null_orphans(launch, "site_code", site_codes, "launch.site_code")
    launch = null_orphans(launch, "agency_code", org_codes, "launch.agency_code")
    return launch


def build_space_objects(launch_tags, org_codes):
    raw = load_gcat("satcat.tsv")
    ldate, ldate_unc = split_dates(col(raw, "LDate", required=True))
    ddate, ddate_unc = split_dates(col(raw, "DDate", required=True))
    # SDate = start of the object's current phase. For debris that is the
    # breakup/separation date, which can be decades after the parent launched.
    sdate, sdate_unc = split_dates(col(raw, "SDate"))
    type_full = col(raw, "Type", required=True)
    op_orbit = col(raw, "OpOrbit")

    so = pd.DataFrame({
        "jcat": col(raw, "JCAT", required=True),
        "satcat_no": as_int(col(raw, "Satcat")),
        "launch_tag": col(raw, "Launch_Tag", required=True),
        "piece": col(raw, "Piece"),
        "name": col(raw, "Name"),
        "type_code": type_full.str[0].str.upper(),
        "subtype": type_full,
        "status_code": col(raw, "Status", required=True),
        "launch_date": ldate,
        "launch_date_uncertain": ldate_unc,
        "sep_date": sdate,
        "sep_date_uncertain": sdate_unc,
        "decay_date": ddate,
        "decay_date_uncertain": ddate_unc,
        "owner_code": col(raw, "Owner"),
        "state_code": col(raw, "State"),
        "manufacturer_code": col(raw, "Manufacturer"),
        "bus": col(raw, "Bus"),
        "mass_kg": num(col(raw, "Mass")),
        "mass_estimated": (col(raw, "MassFlag") == "?").astype("Int64"),
        "dry_mass_kg": num(col(raw, "DryMass")),
        "span_m": num(col(raw, "Span")),
        "shape": col(raw, "Shape"),
        "perigee_km": num(col(raw, "Perigee")),
        "apogee_km": num(col(raw, "Apogee")),
        "inclination_deg": num(col(raw, "Inc")),
        "orbit_class": op_orbit.str.split("/").str[0],
        "op_orbit": op_orbit,
        # 4th character of Type = breakup cause; only meaningful for debris
        "cause_code": type_full.str[3].where(type_full.str[0].str.upper() == "D"),
    })
    so["cause_code"] = so["cause_code"].str.strip().replace("", None)
    so = dedupe(so, "jcat", "space_object")
    so = null_orphans(so, "cause_code", set(DEBRIS_CAUSE), "space_object.cause_code")
    so = null_orphans(so, "launch_tag", launch_tags, "space_object.launch_tag")
    for c in ["owner_code", "state_code", "manufacturer_code"]:
        so = null_orphans(so, c, org_codes, f"space_object.{c}")

    bad_order = (so["decay_date"].notna() & so["launch_date"].notna()
                 & (so["decay_date"] < so["launch_date"])).sum()
    if bad_order:
        note(f"space_object: {bad_order:,} rows have decay_date before "
             f"launch_date (left as is, exclude in lifetime queries)")
    return so


# Descriptions follow GCAT's own docs:
#   planet4589.org/space/gcat/web/intro/type.html    (object type)
#   planet4589.org/space/gcat/web/intro/phases.html  (status codes)
#   planet4589.org/space/gcat/web/intro/orbits.html  (orbit categories)
TYPE_DESC = {
    "P": "Payload",
    "R": "Launch vehicle stage (rocket body)",
    "C": "Component (fairing, adapter, or other part ejected on purpose or by accident)",
    "D": "Fragmentation debris (pieces from a breakup, usually accidental)",
    "Z": "Spurious catalog entry (was in the catalog, but no real object existed)",
}

STATUS_DESC = {
    "O": "In orbit",
    "OX": "In orbit (probably) but lost, no recent tracking data",
    "AO": "Attached in orbit (e.g. mounted on a space station)",
    "R": "Reentered after natural orbital decay",
    # GCAT does not document a '?' suffix on status; this reading is ours
    "R?": "Reentered (uncertain, our reading of GCAT's '?' suffix)",
    "D": "Deorbited (destroyed in the atmosphere by an active deorbit burn)",
    "AR": "Reentered while attached to its parent object",
    "L": "Landed or splashed down intact",
    "L?": "Landed (uncertain, our reading of GCAT's '?' suffix)",
    "E": "Exploded (breakup in orbit; the pieces become debris objects)",
    "C": "Collided with another cataloged object",
    "DK": "Docked with another object",
    "GRP": "Grappled by another object",
    "ATT": "Moved and attached to another object",
    "TFR": "Transferred inside another object",
    "REL": "Released from the object it was attached to",
    "EVA DP": "Taken outside on a spacewalk",
    "N": "Renamed (name or owner changed; tracked under the new name)",
    "DSO": "Passed the deep space boundary",
    "DSA": "Passed the deep space boundary while attached",
    "ERR": "Catalog error (no real object)",
}
# Phase ended with the object destroyed in the atmosphere (natural decay,
# deliberate deorbit, or riding down attached to its parent)
REENTERED = {"R", "R?", "D", "AR"}
# Phase still open: the object is still up there (free, lost, or attached).
# N (renamed) is also in orbit per GCAT's definition; CelesTrak agrees for
# 333 of 337 of them (mostly GEO satellites sold to a new operator).
IN_ORBIT = {"O", "OX", "AO", "N"}

# GCAT orbit codes carry suffixes (LEO/I, GEO/S, ...); clean.py keeps only
# the family. "Altitude" here is GCAT's mean of perigee and apogee heights.
ORBIT_DESC = {
    "ATM": "Atmospheric (apogee below 80 km)",
    "SO": "Suborbital (perigee below the surface)",
    "TA": "Trans-atmospheric (perigee 0 to 80 km)",
    "LLEO": "Lower low Earth orbit (mean altitude 80 to 600 km)",
    "LEO": "Upper low Earth orbit (mean altitude 600 to 2,000 km)",
    "MEO": "Medium Earth orbit (period 2 to 23 hours, low eccentricity)",
    "HEO": "Highly elliptical orbit (includes Molniya orbits)",
    "GTO": "Geosynchronous transfer orbit",
    "GEO": "Geosynchronous orbit (period about 24 hours)",
    "VHEO": "Very high Earth orbit (period over 25 hours)",
    "DSO": "Deep space orbit (out toward the Moon's distance)",
    "CLO": "Cislunar or translunar orbit",
    "EEO": "Earth escape trajectory",
}


# Byte 4 of GCAT's Type string says what caused a debris piece, quoted from
# planet4589.org/space/gcat/web/intro/type.html. Only the codes GCAT allows
# for debris are listed, plus F (fairing), which one debris piece uses.
# deliberate = 1 when someone broke the object up on purpose.
DEBRIS_CAUSE = {
    #       label                         GCAT description                                    deliberate
    "B": ("Battery explosion",           "Battery explosion debris",                              0),
    "F": ("Fairing",                     "Fairings and other covers",                             0),
    "G": ("General",                     "General, miscellaneous debris",                         0),
    "I": ("Accidental collision",        "Impact (accidental collision)",                         0),
    "J": ("Insulation / soft material",  "Anomalous debris (insulation, soft material, ablated material)", 0),
    "K": ("Solid motor slag",            "Possible solid motor slag",                             0),
    "N": ("Nuclear reactor",             "Nuclear reactor, reactor core, RTG or coolant blob",    0),
    "O": ("Released at orbit insertion", "Unknown debris released at orbit insertion",            0),
    "P": ("Leftover propellant",         "Propulsion related, residual-propellant breakup",       0),
    "Q": ("Aerodynamic breakup",         "Aerodynamic breakup at low perigee",                    0),
    "W": ("Weapons test (ASAT)",         "Weapons test, ASAT debris",                             1),
    "X": ("Unknown",                     "Debris of unknown nature",                              0),
    "Z": ("Self-destruct device",        "Breakup debris from on-board destruct device",          1),
}


def build_debris_cause():
    return pd.DataFrame(
        [(c, label, desc, flag) for c, (label, desc, flag) in DEBRIS_CAUSE.items()],
        columns=["cause_code", "label", "description", "deliberate"])


def build_lookups(so):
    types = sorted(so["type_code"].dropna().unique())
    object_type = pd.DataFrame({
        "type_code": types,
        "description": [TYPE_DESC.get(t, "See GCAT docs") for t in types],
    })

    statuses = sorted(so["status_code"].dropna().unique())
    object_status = pd.DataFrame({
        "status_code": statuses,
        "description": [STATUS_DESC.get(s, "See GCAT phase codes") for s in statuses],
        "category": ["reentered" if s in REENTERED
                     else "in_orbit" if s in IN_ORBIT
                     else "other" for s in statuses],
    })

    orbits = sorted(so["orbit_class"].dropna().unique())
    orbit_class = pd.DataFrame({
        "orbit_class": orbits,
        "description": [ORBIT_DESC.get(o, "See GCAT orbit categories") for o in orbits],
    })
    return object_type, object_status, orbit_class


def build_celestrak(so):
    path = RAW / "satcat.csv"
    if not path.exists():
        sys.exit(f"Missing {path}. Download the CelesTrak SATCAT CSV first.")
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    raw = raw.apply(lambda c: c.str.strip())
    raw = raw.mask(raw == "")

    def iso(s):
        return pd.to_datetime(s, errors="coerce").dt.strftime("%Y-%m-%d")

    ck = pd.DataFrame({
        "norad_id": as_int(raw["NORAD_CAT_ID"]),
        "cospar_id": raw["OBJECT_ID"],
        "name": raw["OBJECT_NAME"],
        "object_type": raw["OBJECT_TYPE"],
        "ops_status": raw["OPS_STATUS_CODE"],
        "owner": raw["OWNER"],
        "launch_date": iso(raw["LAUNCH_DATE"]),
        "decay_date": iso(raw["DECAY_DATE"]),
        "period_min": num(raw["PERIOD"]),
        "inclination_deg": num(raw["INCLINATION"]),
        "apogee_km": num(raw["APOGEE"]),
        "perigee_km": num(raw["PERIGEE"]),
        "rcs_m2": num(raw["RCS"]),
        "orbit_center": raw["ORBIT_CENTER"],
    })
    ck = dedupe(ck, "norad_id", "celestrak_object")

    # Link to GCAT only where the catalog number maps to exactly one object.
    counts = so["satcat_no"].value_counts()
    dup_nos = int((counts > 1).sum())
    if dup_nos:
        note(f"space_object: {dup_nos:,} satcat numbers appear on more than "
             f"one GCAT object, so they are not linked to CelesTrak")
    unique = so[so["satcat_no"].isin(counts[counts == 1].index)]
    lookup = dict(zip(unique["satcat_no"].astype(int), unique["jcat"]))
    ck["jcat"] = ck["norad_id"].map(lambda n: lookup.get(int(n)) if pd.notna(n) else None)

    matched = ck["jcat"].notna().sum()
    note(f"celestrak_object: {matched:,} of {len(ck):,} rows "
         f"({matched / len(ck):.1%}) linked to a GCAT object")
    return ck


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    CLEAN.mkdir(parents=True, exist_ok=True)
    print("Cleaning raw data...\n")

    org = build_organizations()
    org_codes = set(org["org_code"])
    site = build_sites()
    lv = build_vehicles(org_codes)
    launch = build_launches(set(site["site_code"]), org_codes)

    # Stub rows for vehicles that launched but are missing from lv.tsv
    missing_lv = sorted(set(launch["lv_type"].dropna()) - set(lv["lv_name"]))
    if missing_lv:
        lv = pd.concat([lv, pd.DataFrame({"lv_name": missing_lv})],
                       ignore_index=True)
        for c in ["min_stages", "max_stages"]:
            lv[c] = as_int(lv[c])
        note(f"launch_vehicle: added {len(missing_lv):,} stub rows for vehicles "
             f"missing from lv.tsv (e.g. {', '.join(missing_lv[:5])})")

    so = build_space_objects(set(launch["launch_tag"]), org_codes)
    object_type, object_status, orbit_class = build_lookups(so)
    ck = build_celestrak(so)

    print("Writing clean CSVs (parents first):")
    write(org, "organization")
    write(site, "launch_site")
    write(lv, "launch_vehicle")
    write(launch, "launch")
    write(object_type, "object_type")
    write(object_status, "object_status")
    write(orbit_class, "orbit_class")
    write(build_debris_cause(), "debris_cause")
    write(so, "space_object")
    write(ck, "celestrak_object")

    print("\nData quality report:")
    for line in REPORT:
        print(f"  - {line}")

    cat = so["status_code"].map(dict(zip(object_status["status_code"],
                                         object_status["category"])))
    # Type Z entries are spurious (never real objects), so the stats skip them
    real = so["type_code"] != "Z"
    cat = cat[real]
    print("\nQuick facts (excluding spurious type Z entries):")
    print(f"  - space objects: {real.sum():,} (plus {(~real).sum():,} spurious)")
    print(f"  - debris (type D): {(so['type_code'] == 'D').sum():,} "
          f"({(so.loc[real, 'type_code'] == 'D').mean():.1%})")
    print(f"  - reentered: {(cat == 'reentered').sum():,}   "
          f"in orbit: {(cat == 'in_orbit').sum():,}   "
          f"other: {(cat == 'other').sum():,}")
    print(f"  - objects with no matching orbital launch: "
          f"{so['launch_tag'].isna().sum():,}")
    print("\nDone.")


if __name__ == "__main__":
    main()
