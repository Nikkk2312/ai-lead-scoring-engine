"""Reading lead files: good files, odd files and broken files."""
import pytest

import ingestion
from ingestion import IngestionError, parse_lead_bytes


def pairs(leads):
    return [(lead["company_name"], lead["domain"]) for lead in leads]


def test_plain_csv_and_domain_cleanup():
    leads, notes = parse_lead_bytes(b"company_name,domain\nAcme,acme.example\nBeta,https://www.beta.example/path\n")
    assert pairs(leads) == [("Acme", "acme.example"), ("Beta", "beta.example")]
    assert notes == []


def test_common_header_names_are_recognised():
    leads, _ = parse_lead_bytes(b"Company,Website\nAcme,acme.example\n")
    assert pairs(leads) == [("Acme", "acme.example")]


def test_semicolon_file_with_byte_order_mark():
    raw = "﻿Name;Domain\nAcme;acme.example\n".encode("utf-8")
    leads, _ = parse_lead_bytes(raw)
    assert pairs(leads) == [("Acme", "acme.example")]


def test_file_saved_in_an_old_windows_encoding_keeps_its_accents():
    raw = "company_name,domain\nCafé Co,cafe.example\n".encode("latin-1")
    leads, _ = parse_lead_bytes(raw)
    assert pairs(leads) == [("Café Co", "cafe.example")]


def test_custom_column_names():
    leads, _ = parse_lead_bytes(b"Firm,Site\nAcme,acme.example\n", {"company_name": "Firm", "domain": "Site"})
    assert pairs(leads) == [("Acme", "acme.example")]


def test_custom_column_that_is_missing_names_the_columns_found():
    with pytest.raises(IngestionError) as error:
        parse_lead_bytes(b"Firm,Site\nAcme,acme.example\n", {"company_name": "Nope"})
    assert "Nope" in str(error.value)
    assert "Firm, Site" in str(error.value)


def test_no_domain_column_gives_a_plain_message():
    with pytest.raises(IngestionError) as error:
        parse_lead_bytes(b"foo,bar\n1,2\n")
    assert "No domain column found" in str(error.value)
    assert "foo, bar" in str(error.value)


@pytest.mark.parametrize("raw,text", [
    (b"", "empty"),
    (b"company_name,domain\n", "No usable rows"),
    (b"PK\x03\x04binarystuff", "Excel"),
    (bytes(range(256)), "not text"),
])
def test_unusable_files_are_refused_with_a_reason(raw, text):
    with pytest.raises(IngestionError) as error:
        parse_lead_bytes(raw)
    assert text in str(error.value)


def test_bad_rows_are_skipped_and_explained():
    raw = (b"company_name,domain\nAcme,not a domain\nGood,good.example\n"
           b"Dup,good.example\n,nameless.example\n")
    leads, notes = parse_lead_bytes(raw)
    assert pairs(leads) == [("Good", "good.example"), ("Nameless", "nameless.example")]
    text = " ".join(notes)
    assert "not a valid domain" in text
    assert "duplicate" in text
    assert "no company name" in text


def test_short_rows_do_not_crash():
    leads, notes = parse_lead_bytes(b"company_name,domain,industry\nAcme\nGood,good.example\n")
    assert pairs(leads) == [("Good", "good.example")]
    assert any("no domain" in note for note in notes)


def test_optional_columns_are_kept():
    raw = (b"company_name,domain,hq_country,industry,founding_year,employee_estimate\n"
           b"Acme,acme.example,Canada,Software,2015,120\n")
    leads, _ = parse_lead_bytes(raw)
    assert leads[0]["hq_country"] == "Canada"
    assert leads[0]["industry"] == "Software"
    assert str(leads[0]["founding_year"]) == "2015"
    assert str(leads[0]["employee_estimate"]) == "120"


def test_missing_file_raises_instead_of_exiting():
    """Regression: a missing file used to end the whole program with sys.exit."""
    with pytest.raises(IngestionError) as error:
        ingestion.read_lead_file("no_such_file.csv")
    assert "File not found" in str(error.value)


def test_file_on_disk(tmp_path):
    path = tmp_path / "leads.csv"
    path.write_text("company_name,domain\nAcme,acme.example\n", encoding="utf-8")
    assert pairs(ingestion.prepare_leads(str(path))) == [("Acme", "acme.example")]


def test_records_from_the_webhook():
    leads, notes = ingestion.leads_from_records([
        {"company_name": "A", "domain": "a.example"},
        {"domain": "bad"},
        "x",
        {"company": "B", "website": "b.example"},
    ])
    assert pairs(leads) == [("A", "a.example"), ("B", "b.example")]
    assert len(notes) == 2


@pytest.mark.parametrize("raw,clean", [
    ("https://www.Acme.example/pricing?x=1", "acme.example"),
    ("  ACME.EXAMPLE  ", "acme.example"),
    ("http://acme.example:8080", "acme.example"),
])
def test_domain_normalising(raw, clean):
    assert ingestion.normalize_domain(raw) == clean


@pytest.mark.parametrize("domain,ok", [("acme.example", True), ("sub.acme.co.uk", True),
                                       ("not a domain", False), ("localhost", False), ("", False)])
def test_domain_validation(domain, ok):
    assert ingestion.is_valid_domain(domain) is ok
