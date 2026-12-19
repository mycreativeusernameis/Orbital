"""Chain-level electrical and frequency-plan validation.

Runs after the solver on complete chain results. Component-specific operating checks
(band coverage, LO drive…) are executed by the solver through each definition; this
module adds checks that need the whole chain: compression margins, image rejection
ahead of each mixer, and overall SNR sanity.
"""

from __future__ import annotations

from collections.abc import Iterable

from orbital.core.formatting import format_frequency, format_number
from orbital.core.issues import Issue, IssueCollector
from orbital.engine.results import ChainResult

COMPRESSION_MARGIN_DB = 3.0
"""Warn when a stage's output signal is within this margin of its P1dB."""

MIN_IMAGE_REJECTION_DB = 20.0
"""Warn when the image band is attenuated by less than this ahead of a mixer."""


def validate_chains(chains: Iterable[ChainResult]) -> list[Issue]:
    found = IssueCollector()
    for chain in chains:
        _check_compression(chain, found)
        _check_image_rejection(chain, found)
        _check_snr(chain, found)
    return found.issues


def _check_compression(chain: ChainResult, found: IssueCollector) -> None:
    for stage in chain.stages:
        if stage.output_p1db_dbm is None:
            continue
        margin = stage.output_p1db_dbm - stage.signal_power_dbm
        if margin < COMPRESSION_MARGIN_DB:
            state = "exceeds" if margin < 0 else "is within 3 dB of"
            found.warning(
                "COMPRESSION",
                f"{stage.label}: output signal {format_number(stage.signal_power_dbm, 1, signed=True)} dBm "
                f"{state} its P1dB of {format_number(stage.output_p1db_dbm, 1, signed=True)} dBm "
                "(compression is not simulated).",
                nodes=[stage.node_id],
                hint="Reduce the gain ahead of this stage or use a device with a higher P1dB.",
            )


def _check_image_rejection(chain: ChainResult, found: IssueCollector) -> None:
    for conversion in chain.conversions:
        if conversion.image_hz is None or conversion.image_rejection_db is None:
            continue
        if conversion.image_rejection_db < MIN_IMAGE_REJECTION_DB:
            found.warning(
                "IMAGE_UNFILTERED",
                f"{conversion.label}: image band at {format_frequency(conversion.image_hz)} is attenuated by only "
                f"{conversion.image_rejection_db:.1f} dB ahead of the mixer (image noise is not folded into the "
                "cascade).",
                nodes=[conversion.node_id],
                hint="Add a band-pass pre-selection filter before the mixer.",
            )


def _check_snr(chain: ChainResult, found: IssueCollector) -> None:
    kpis = chain.kpis
    if kpis.output_snr_db < 0.0:
        found.warning(
            "LOW_SNR",
            f"Output SNR is {format_number(kpis.output_snr_db, 1)} dB: the carrier is buried in noise.",
            nodes=[chain.source.node_id],
        )
    if chain.stages and kpis.total_gain_db < 0.0:
        found.info(
            "NET_LOSS",
            f"The chain from {chain.source.label} has a net loss of {format_number(-kpis.total_gain_db, 1)} dB.",
            nodes=[chain.source.node_id],
        )
