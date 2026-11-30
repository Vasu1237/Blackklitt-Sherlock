import csv
from pathlib import Path

from pypdf import PdfWriter

from blacklitt_data.calibration import import_calibration_packs
from blacklitt_data.collector import verify_run


def test_import_calibration_packs_creates_a_verifiable_annual_report_run(tmp_path, monkeypatch):
    manifest = tmp_path / "manifest.csv"
    with manifest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["pack_id", "company_name (fictional)", "peer_group", "years_covered"])
        writer.writeheader()
        writer.writerow({"pack_id": "CAL-001", "company_name (fictional)": "Quorin Cars Ltd", "peer_group": "Auto", "years_covered": "FY2022-FY2026"})
    packs = tmp_path / "packs" / "CAL-001"
    packs.mkdir(parents=True)
    writer = PdfWriter()
    for _ in range(5):
        writer.add_blank_page(width=612, height=792)
    with (packs / "annual_reports_FY2022_to_FY2026.pdf").open("wb") as handle:
        writer.write(handle)
    monkeypatch.setattr(
        "blacklitt_data.calibration._spans",
        lambda _pdf: [(f"FY202{year}-2{year + 1}", year, year + 1) for year in range(5)],
    )

    result = import_calibration_packs(
        packs_root=tmp_path / "packs", manifest_file=manifest, pack_ids=["CAL-001"],
        output=tmp_path / "calibration_store", subsector="Passenger Vehicle OEM",
    )
    assert result["ready_for_extraction"] is True
    assert verify_run(tmp_path / "calibration_store" / "document_store")["passed"] is True
    universe = (tmp_path / "calibration_store" / "company_universe.csv").read_text(encoding="utf-8")
    assert "Passenger Vehicle OEM" in universe
