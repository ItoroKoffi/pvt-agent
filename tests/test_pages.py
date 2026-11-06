"""PageStore on a dev report, and the dev/test guard."""

from __future__ import annotations

import pymupdf
import pytest

from conftest import DRAUGEN
from pvt_agent.pages import PageStore
from pvt_agent.splits import SplitViolationError, ids_in, load_splits

pytestmark = pytest.mark.data


def test_text_is_per_page_and_one_based(store: PageStore) -> None:
    assert store.page_count(DRAUGEN) == 16
    # Page 2 of the Draugen report is Core Lab's cover letter.
    assert "CORE LABORATORIES" in store.text(DRAUGEN, 2)
    assert store.page(DRAUGEN, 2).text == store.text(DRAUGEN, 2)
    assert [p.number for p in store.pages(DRAUGEN)] == list(range(1, 17))
    with pytest.raises(IndexError):
        store.text(DRAUGEN, 0)
    with pytest.raises(IndexError):
        store.text(DRAUGEN, 17)


def test_image_rendered_on_demand_then_reused(store: PageStore) -> None:
    png = store.image_path(DRAUGEN, 5)
    assert png == store.pages_dir / DRAUGEN / "page_5.png"
    assert png.exists()
    first_mtime = png.stat().st_mtime_ns
    # A4 at 200 DPI is about 1650 x 2340 pixels.
    pix = pymupdf.Pixmap(str(png))
    assert 1500 < pix.width < 1800 and 2200 < pix.height < 2500
    # Second call returns the cached file without re-rendering.
    assert store.image_path(DRAUGEN, 5).stat().st_mtime_ns == first_mtime


def test_only_dev_reports_listed(store: PageStore) -> None:
    assert set(store.report_ids()) <= set(ids_in("dev"))
    assert DRAUGEN in store.report_ids()


def test_test_reports_are_refused_without_opening_them(store: PageStore) -> None:
    test_id = ids_in("test")[0]
    with pytest.raises(SplitViolationError):
        store.text(test_id, 1)
    with pytest.raises(SplitViolationError):
        store.image_path(test_id, 1)
    assert not (store.pages_dir / test_id).exists()  # nothing rendered


def test_unlisted_report_is_refused(store: PageStore) -> None:
    with pytest.raises(KeyError, match="not in data/splits.json"):
        store.text("some_new_report", 1)


def test_splits_file_shape() -> None:
    splits = load_splits()
    assert len(ids_in("dev")) == 3 and len(ids_in("test")) == 8
    assert splits[DRAUGEN].wellbore == "6407/9-1"
