"""Create a small pandas DataFrame and save it to ``people.csv`` next to this script."""

from pathlib import Path

import pandas as pd

OUTPUT_PATH = Path(__file__).resolve().parent / "people.csv"


def create_people_dataframe() -> pd.DataFrame:
    """Return a DataFrame with 5 rows and 2 columns (name, age)."""
    return pd.DataFrame(
        {
            "name": ["Alice", "Bob", "Charlie", "Diana", "Eve"],
            "age": [25, 30, 35, 28, 22],
        }
    )


def save_dataframe_to_csv(df: pd.DataFrame, path: Path) -> Path:
    """Write ``df`` to ``path`` as CSV (without the index) and return the path."""
    df.to_csv(path, index=False)
    return path


def main() -> None:
    """Build the DataFrame, save it to ``OUTPUT_PATH``, and print it back."""
    df = create_people_dataframe()
    print(df)

    csv_path = save_dataframe_to_csv(df, OUTPUT_PATH)
    print(pd.read_csv(csv_path))


if __name__ == "__main__":
    main()
