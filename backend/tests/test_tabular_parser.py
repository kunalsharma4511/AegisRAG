import pytest

pd = pytest.importorskip("pandas")

from app.ingestion.chunker import approx_token_count
from app.ingestion.parsers.tabular_parser import parse_tabular


def test_csv_rows_are_schema_aware(tmp_path):
    p = tmp_path / "pay.csv"
    p.write_text("Name,Grade,Salary\nAna,L4,5200\nBo,L2,\n,,\n")
    cs = parse_tabular(p, ".csv", approx_token_count, target=200)
    assert len(cs) == 1
    c = cs[0]
    assert c.kind == "table_rows" and c.page_number == 1
    assert "Columns: Name, Grade, Salary" in c.text
    assert "Row 2: Name: Ana; Grade: L4; Salary: 5200" in c.text
    assert "Row 3: Name: Bo; Grade: L2" in c.text and "Salary:" not in c.text.split("Row 3:")[1]
    assert c.location == "rows 2-3"


def test_large_csv_splits_and_every_chunk_repeats_header(tmp_path):
    p = tmp_path / "big.csv"
    p.write_text("id,name\n" + "\n".join(f"{i},person{i}" for i in range(300)))
    cs = parse_tabular(p, ".csv", approx_token_count, target=60)
    assert len(cs) > 3
    assert all(c.text.startswith("Columns: id, name") for c in cs)
    assert sum(c.text.count("\nRow ") for c in cs) == 300


def test_xlsx_sheet_index_is_page_number(tmp_path):
    pytest.importorskip("openpyxl")
    p = tmp_path / "book.xlsx"
    with pd.ExcelWriter(p) as w:
        pd.DataFrame({"a": ["1"], "b": ["2"]}).to_excel(w, sheet_name="First", index=False)
        pd.DataFrame({"x": ["9"]}).to_excel(w, sheet_name="Second", index=False)
    cs = parse_tabular(p, ".xlsx", approx_token_count, target=200)
    assert [c.page_number for c in cs] == [1, 2]
    assert cs[1].text.startswith("Sheet: Second") and cs[1].location == "Second rows 2-2"
