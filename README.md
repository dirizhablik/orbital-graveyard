# Orbital Graveyard | Group 43

This project uses MySQL to compare orbital debris records from Jonathan McDowell’s General Catalog of Artificial Space Objects (GCAT) and the CelesTrak Satellite Catalog (SATCAT). If you already have the populated `orbital_graveyard` database, skip to step 4 to run the six analysis queries.

## 1. Set up the project

Extract the ZIP and open a Bash terminal in the `group43_supporting_code` folder, where you can see `scripts/` and `sql/`. Use Python 3 and a running MySQL 8.0 server with the `mysql` command available. The optional diagram also needs the Graphviz `dot` command.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install 'pandas>=2,<3' reportlab
export MYSQL_USER=root
```

Replace `root` with your MySQL username if needed. To build the database from scratch, the account must be able to create the database, tables, and stored function and load data.

## 2. Prepare the data

The ZIP contains the code. To rebuild the database, create the folder below and place these six source files in it using the exact filenames shown. Use the original project data snapshot to reproduce the submitted results. Newer catalogs can give different counts.

```bash
mkdir -p data/raw
```

| Source | Files to place in `data/raw/` |
| --- | --- |
| GCAT, tab-separated catalog files | `orgs.tsv`, `sites.tsv`, `lv.tsv`, `launch.tsv`, `satcat.tsv` |
| CelesTrak, full satellite catalog in CSV format | `satcat.csv` |

```bash
python scripts/clean.py
```

The script writes one CSV per table to `data/clean/` and prints a data quality report. If you already have the ten cleaned CSVs, place them in `data/clean/` and go directly to step 3.

## 3. Create and load the database

**Running `schema.sql` drops and recreates `orbital_graveyard`, deleting any existing data in that database.** Use this step for a fresh build. Run both commands from the project folder so MySQL can resolve the CSV paths.

```bash
mysql -u "$MYSQL_USER" -p < sql/schema.sql
mysql --local-infile=1 -u "$MYSQL_USER" -p orbital_graveyard < sql/load.sql
```

Enter your MySQL password when prompted. The load requires the server’s `local_infile` setting to be enabled as well. At the end of the import, check the row counts for all ten tables and confirm that each foreign-key check reports zero orphan rows.

## 4. Run the analysis

```bash
mysql --table -u "$MYSQL_USER" -p orbital_graveyard < sql/queries.sql
```

This prints the six result tables in order, from debris per launch vehicle (Q1) through differences between GCAT and CelesTrak (Q6). The comment above each query explains the question it answers.

## 5. Generate the PDF and diagram (optional)

The Python scripts call MySQL without an interactive password prompt. If your client requires a password, enter it once for this Bash session. The input stays hidden as you type.

```bash
read -rsp 'MySQL password: ' MYSQL_PWD
echo
export MYSQL_PWD
python scripts/build_queries_pdf.py
python scripts/build_eer.py
unset MYSQL_PWD
```

The first script runs all six queries against the loaded database and writes `deliverables/group43_queries_and_output.pdf`. The second reads the table definitions and relationships from MySQL and writes `deliverables/eer_diagram.png`. The PDF generator produces the query report. The AI-use note in the submitted PDF was added separately.

## AI use

Our group used Claude Code to design the report template and outline how the queries and their results would be presented. We also used Claude Code to draft this README from the submitted scripts.
