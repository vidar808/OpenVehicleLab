"""Offline research reference index. No executable profiles or scan operations."""

import re
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


Label = Annotated[str, Field(min_length=1, max_length=96, pattern=r"^\S(?:[^\r\n]*\S)?$")]
Link = Annotated[str, Field(pattern=r"^https://[^\s/]+/\S+$")]


class Scope(Record):
    market: Label | None = None
    make: Label | None = None
    model: Label | None = None
    year: int | None = Field(default=None, ge=1886, le=9999)
    powertrain: Label | None = None
    transmission: Label | None = None
    test_group: Label | None = None
    module: Label | None = None
    subtype: Label | None = None
    calibration: Label | None = None


class Subject(Record):
    operation: Literal["dtc", "protocol"]
    feature: Label
    scope: Scope

    @model_validator(mode="after")
    def check_feature(self) -> Self:
        if self.operation == "dtc":
            if not re.fullmatch(r"[PBCU][0-3][0-9A-F]{3}", self.feature):
                raise ValueError("Use an uppercase OBD code and supply any subtype separately")
        elif self.scope.subtype is not None:
            raise ValueError("A protocol lookup has no DTC subtype")
        return self


class Query(Subject):
    synthetic: bool = False


class Reference(Subject):
    source_id: Label
    edition: Label
    url: Link
    rights: Literal["link-only"] = "link-only"
    limitations: str = Field(min_length=1)

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        required = {"market", "make", "model", "year", "powertrain"}
        if self.operation == "dtc":
            required.add("module")
        if not required.issubset(self.scope.model_dump(exclude_none=True)):
            raise ValueError("Reference needs a specific vehicle variant and DTC module")
        return self


class Withdrawal(Record):
    source_id: Label
    edition: Label
    url: Link


class Assessment(Record):
    reference: Reference
    disposition: Literal["matched", "incomplete", "excluded", "withdrawn"]
    missing: tuple[str, ...]
    mismatched: tuple[str, ...]
    unchecked: tuple[str, ...]
    withdrawal: Withdrawal | None


class Result(Record):
    status: Literal["candidate", "ambiguous", "incomplete", "unknown", "synthetic"]
    assessments: tuple[Assessment, ...] = ()


class Catalog(Record):
    references: tuple[Reference, ...]
    withdrawals: tuple[Withdrawal, ...] = ()

    @model_validator(mode="after")
    def check_index(self) -> Self:
        if len(set(self.references)) != len(self.references):
            raise ValueError("Duplicate reference")
        withdrawn = {w.source_id for w in self.withdrawals}
        if len(withdrawn) != len(self.withdrawals):
            raise ValueError("Duplicate withdrawal")
        if withdrawn - {r.source_id for r in self.references}:
            raise ValueError("Withdrawal needs its historical reference")
        return self

    def lookup(self, query: Query) -> Result:
        if query.synthetic:
            return Result(status="synthetic")

        withdrawn = {w.source_id: w for w in self.withdrawals}
        supplied = query.scope.model_dump(exclude_none=True)
        assessments = []
        for ref in self.references:
            if (ref.operation, ref.feature) != (query.operation, query.feature):
                continue
            required = ref.scope.model_dump(exclude_none=True)
            missing = tuple(k for k in required if k not in supplied)
            mismatched = tuple(k for k in required if k in supplied and supplied[k] != required[k])
            notice = withdrawn.get(ref.source_id)
            if notice:
                disposition = "withdrawn"
            elif mismatched:
                disposition = "excluded"
            elif missing:
                disposition = "incomplete"
            else:
                disposition = "matched"
            assessments.append(
                Assessment(
                    reference=ref,
                    disposition=disposition,
                    missing=missing,
                    mismatched=mismatched,
                    unchecked=tuple(k for k in supplied if k not in required),
                    withdrawal=notice,
                )
            )

        matches = sum(a.disposition == "matched" for a in assessments)
        if matches > 1:
            status = "ambiguous"
        elif any(a.disposition == "incomplete" for a in assessments):
            status = "incomplete"
        elif matches:
            status = "candidate"
        else:
            status = "unknown"
        return Result(status=status, assessments=tuple(assessments))
