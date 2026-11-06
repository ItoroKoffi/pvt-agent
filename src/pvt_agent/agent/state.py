"""
The agent's working record: the values found so far, held in Python.

The LLM never holds the record in its context and never retypes numbers.
It sees short summaries and changes the record only through tools
(add, update by id, remove by id), and every change is logged with the
agent's reason. That keeps the numbers exactly as the extractor read
them and gives a full audit trail for the trace and the code review.

Value ids are "v1", "v2", ... in the order values were added, and are
never reused, so an id in an old tool result still means the same value.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from pvt_agent.schema import ExtractionRecord, PVTValue

# Fields the agent may change with update_value. Provenance is set by the
# extractor (file, page, method) and is not editable, except that the page
# can be corrected; label_source belongs to labels only.
EDITABLE_FIELDS = {"property", "value", "unit_as_printed", "test_type", "pressure", "temperature",
                   "basis", "sample_id", "flags", "page"}


class RecordError(ValueError):
    """A change the working record refuses (unknown id, invalid value, no reason)."""


@dataclass(frozen=True)
class Change:
    """One logged change to the working record."""

    n: int  # running number of the change
    action: str  # "add" | "update" | "remove"
    value_id: str
    reason: str
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class WorkingRecord:
    """Values found so far for one report, plus the log of every change.

    Args:
        report_id, wellbore, document_name: copied into the final
            ExtractionRecord.
    """

    def __init__(self, report_id: str, wellbore: str | None = None,
                 document_name: str | None = None) -> None:
        self.report_id = report_id
        self.wellbore = wellbore
        self.document_name = document_name
        self._values: dict[str, PVTValue] = {}  # insertion order = id order
        self._next_id = 1
        self.log: list[Change] = []

    # -- reading --------------------------------------------------------------

    @property
    def version(self) -> int:
        """Number of changes so far; run_checks results are valid for one version."""
        return len(self.log)

    def ids(self) -> list[str]:
        return list(self._values)

    def get(self, value_id: str) -> PVTValue:
        try:
            return self._values[value_id]
        except KeyError:
            raise RecordError(f"no value {value_id!r}; ids are {self._id_range()}") from None

    def __len__(self) -> int:
        return len(self._values)

    def to_record(self, created_by: str, notes: str | None = None) -> ExtractionRecord:
        """The values as an ExtractionRecord, in id order (see ids())."""
        return ExtractionRecord(report_id=self.report_id, wellbore=self.wellbore,
                                document_name=self.document_name, created_by=created_by,
                                values=list(self._values.values()), notes=notes)

    # -- changing -------------------------------------------------------------

    def add(self, values: list[PVTValue], reason: str) -> list[str]:
        """Add values; returns their new ids."""
        self._need_reason(reason)
        ids = []
        for v in values:
            vid = f"v{self._next_id}"
            self._next_id += 1
            self._values[vid] = v
            self._log("add", vid, reason, None, v)
            ids.append(vid)
        return ids

    def update(self, value_id: str, changes: dict[str, Any], reason: str) -> PVTValue:
        """Change fields of one value. The result is validated against the
        schema; an invalid change is refused and the value is unchanged."""
        self._need_reason(reason)
        old = self.get(value_id)
        unknown = set(changes) - EDITABLE_FIELDS
        if unknown:
            raise RecordError(f"can't change {sorted(unknown)}; editable: {sorted(EDITABLE_FIELDS)}")
        data = old.model_dump(mode="json")
        changes = dict(changes)
        if "page" in changes:
            data["provenance"]["page"] = changes.pop("page")
        data.update(changes)
        try:
            new = PVTValue.model_validate(data)
        except ValidationError as exc:
            raise RecordError("invalid change: " + "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())) from None
        self._values[value_id] = new
        self._log("update", value_id, reason, old, new)
        return new

    def remove(self, value_id: str, reason: str) -> None:
        self._need_reason(reason)
        old = self.get(value_id)
        del self._values[value_id]
        self._log("remove", value_id, reason, old, None)

    # -- internals ------------------------------------------------------------

    def _log(self, action: str, vid: str, reason: str, before: PVTValue | None,
             after: PVTValue | None) -> None:
        self.log.append(Change(len(self.log) + 1, action, vid, reason,
                               before.model_dump(mode="json") if before else None,
                               after.model_dump(mode="json") if after else None))

    @staticmethod
    def _need_reason(reason: str) -> None:
        if not reason or not reason.strip():
            raise RecordError("every change needs a reason")

    def _id_range(self) -> str:
        ids = self.ids()
        return f"{ids[0]}..{ids[-1]}" if ids else "(none yet)"


def describe(vid: str, v: PVTValue) -> str:
    """One short line for the agent, e.g.
    'v12 solution_gor 155.8 [None] DL p=237 BARG T=72.8 C p.12 basis="Rsd: ..."'."""
    p = f" p={v.pressure.value:g} {v.pressure.unit}" if v.pressure else ""
    t = f" T={v.temperature.value:g} {v.temperature.unit}" if v.temperature else ""
    basis = f' basis="{v.basis[:60]}"' if v.basis else ""
    flags = f" flags={v.flags}" if v.flags else ""
    val = "null" if v.value is None else f"{v.value:g}"
    return (f"{vid} {v.property.value} {val} [{v.unit_as_printed}] {v.test_type.value}{p}{t} "
            f"p.{v.provenance.page}{basis}{flags}")
