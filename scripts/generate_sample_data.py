#!/usr/bin/env python3
"""
Generate augmented CUR data with synthetic DataZone domain/project tags.

Reads the real CUR Parquet file, randomly assigns synthetic DomainId/ProjectId
pairs to each row, and writes an augmented Parquet file for testing the
enrichment pipeline.
"""

import pandas as pd
import numpy as np

# --- Configuration ---
INPUT_FILE = "MyCurReport-00001.snappy.parquet"
OUTPUT_FILE = "MyCurReport-augmented.snappy.parquet"

# Synthetic domain/project mappings (3 domains × 3-5 projects each)
DOMAINS = ["dzd_domain1", "dzd_domain2", "dzd_domain3", "dzd_5u6bunswhz1mxz"]
PROJECTS_PER_DOMAIN = {
    "dzd_domain1": ["proj_a1", "proj_a2", "proj_a3"],
    "dzd_domain2": ["proj_b1", "proj_b2"],
    "dzd_domain3": ["proj_c1", "proj_c2", "proj_c3", "proj_c4", "proj_c5"],
    "dzd_5u6bunswhz1mxz": ["c6un9vs9umilnr", "4n22p85o8vkenb", "b4wyat47xi5msn"],
}

# Column names matching CUR 2.0 cost allocation tag format
DOMAIN_COL = "resource_tags_user_amazondatazone_domain_id"
PROJECT_COL = "resource_tags_user_amazondatazone_project"


def generate_augmented_cur(input_file: str = INPUT_FILE, output_file: str = OUTPUT_FILE) -> None:
    """Read real CUR, assign synthetic tags, write augmented Parquet."""
    print(f"Reading CUR file: {input_file}")
    df = pd.read_parquet(input_file)
    print(f"  Rows: {len(df)}, Columns: {len(df.columns)}")

    # Flatten domain/project pairs
    pairs = [
        (domain, project)
        for domain, projects in PROJECTS_PER_DOMAIN.items()
        for project in projects
    ]
    print(f"  Synthetic pairs: {len(pairs)} (across {len(DOMAINS)} domains)")

    # Randomly assign pairs to rows
    rng = np.random.default_rng(seed=42)
    indices = rng.integers(0, len(pairs), size=len(df))

    df[DOMAIN_COL] = [pairs[i][0] for i in indices]
    df[PROJECT_COL] = [pairs[i][1] for i in indices]

    print(f"Writing augmented CUR file: {output_file}")
    df.to_parquet(output_file, compression="snappy", index=False)

    # Print distribution summary
    print("\nTag distribution:")
    for domain in DOMAINS:
        domain_rows = df[df[DOMAIN_COL] == domain]
        print(f"  {domain}: {len(domain_rows)} rows")
        for project in PROJECTS_PER_DOMAIN[domain]:
            project_rows = domain_rows[domain_rows[PROJECT_COL] == project]
            print(f"    {project}: {len(project_rows)} rows")

    print(f"\nDone. Augmented file written to {output_file}")


if __name__ == "__main__":
    generate_augmented_cur()
