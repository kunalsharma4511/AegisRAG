"""Row-level, schema-aware serialisation of .csv / .xlsx with Pandas.

Every chunk repeats the sheet name and column list, then holds as many rows as fit:
    Sheet: Payroll
    Columns: Name, Grade, Salary
    Row 2: Name: Ana; Grade: L4; Salary: 5200
so a retrieved chunk is understandable on its own. `page_number` = sheet index (1-based).
Formulas show their last cached value (that is what Excel stored); never-calculated cells are empty.
"""
from pathlib import Path

from app.ingestion.chunker import Chunk, TokenCounter, split_words


def _clean_columns(cols) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for i, c in enumerate(cols):
        name = str(c).strip()
        if not name or name.startswith("Unnamed:"):
            name = f"column_{i + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        out.append(name)
    return out


def _read_frames(path: Path, ext: str) -> dict[str, "object"]:
    import pandas as pd

    if ext == ".csv":
        df = pd.read_csv(
            path, sep=None, engine="python", dtype=str, keep_default_na=False,
            encoding="utf-8-sig", encoding_errors="replace", on_bad_lines="skip",
        )
        return {"data": df}
    return pd.read_excel(path, sheet_name=None, dtype=str, keep_default_na=False, engine="openpyxl")


def parse_tabular(path: Path, ext: str, counter: TokenCounter, target: int = 400) -> list[Chunk]:
    chunks: list[Chunk] = []
    for sheet_idx, (sheet, df) in enumerate(_read_frames(path, ext).items(), start=1):
        if df.empty:
            continue
        cols = _clean_columns(df.columns)
        header = f"Sheet: {sheet}\nColumns: {', '.join(cols)}" if ext == ".xlsx" else f"Columns: {', '.join(cols)}"
        budget = max(target - counter(header) - 5, target // 4)

        cur: list[str] = []
        first_row = last_row = 0

        def emit() -> None:
            if cur:
                chunks.append(Chunk(
                    text=header + "\n" + "\n".join(cur),
                    page_number=sheet_idx,
                    heading_path=[str(sheet)] if ext == ".xlsx" else [],
                    kind="table_rows",
                    location=f"{sheet} rows {first_row}-{last_row}" if ext == ".xlsx" else f"rows {first_row}-{last_row}",
                ))

        for offset, row in enumerate(df.itertuples(index=False)):
            row_no = offset + 2  # header is row 1
            cells = [f"{c}: {str(v).strip()}" for c, v in zip(cols, row) if str(v).strip()]
            if not cells:
                continue
            line = f"Row {row_no}: " + "; ".join(cells)
            if counter(line) > budget:
                emit(); cur = []
                for piece in split_words(line, budget, counter):
                    first_row = last_row = row_no
                    cur = [piece]; emit(); cur = []
                continue
            if cur and counter("\n".join(cur + [line])) > budget:
                emit(); cur = []
            if not cur:
                first_row = row_no
            cur.append(line)
            last_row = row_no
        emit()
    return chunks
