"""Tabular stage-by-stage report of a chain (cascade table and CSV export).

Pure engine code: the GUI table and the CSV writer share these rows and columns.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from orbital.engine.results import ChainResult


@dataclass(frozen=True, slots=True)
class CascadeRow:
    point: int
    node_id: str
    label: str
    component: str
    frequency_hz: float
    gain_db: float | None
    noise_figure_db: float | None
    noise_temperature_k: float | None
    cumulative_gain_db: float | None
    cumulative_noise_figure_db: float | None
    cumulative_noise_temperature_k: float | None
    contribution_k: float
    contribution_percent: float
    signal_dbm: float
    noise_dbm: float
    snr_db: float


@dataclass(frozen=True, slots=True)
class Column:
    header: str
    unit: str
    decimals: int
    value: Callable[[CascadeRow], float | str | None]
    numeric: bool = True


COLUMNS: tuple[Column, ...] = (
    Column("#", "", 0, lambda r: r.point),
    Column("Stage", "", 0, lambda r: r.label, numeric=False),
    Column("Component", "", 0, lambda r: r.component, numeric=False),
    Column("Frequency", "MHz", 3, lambda r: r.frequency_hz / 1e6),
    Column("Gain", "dB", 2, lambda r: r.gain_db),
    Column("NF", "dB", 2, lambda r: r.noise_figure_db),
    Column("Te", "K", 1, lambda r: r.noise_temperature_k),
    Column("Cum. Gain", "dB", 2, lambda r: r.cumulative_gain_db),
    Column("Cum. NF", "dB", 3, lambda r: r.cumulative_noise_figure_db),
    Column("Cum. Te", "K", 2, lambda r: r.cumulative_noise_temperature_k),
    Column("ΔT_sys", "K", 2, lambda r: r.contribution_k),
    Column("Share", "%", 1, lambda r: r.contribution_percent),
    Column("Signal", "dBm", 2, lambda r: r.signal_dbm),
    Column("Noise in B", "dBm", 2, lambda r: r.noise_dbm),
    Column("SNR", "dB", 2, lambda r: r.snr_db),
)


def cascade_rows(chain: ChainResult, component_names: Mapping[str, str] | None = None) -> list[CascadeRow]:
    """Point 0 is the antenna terminals; point k the output of stage k."""
    names = component_names or {}
    source = chain.source
    t_sys = chain.kpis.system_noise_temperature_k
    rows = [
        CascadeRow(
            point=0,
            node_id=source.node_id,
            label=source.label,
            component=names.get(source.node_id, "Antenna"),
            frequency_hz=source.frequency_hz,
            gain_db=None,
            noise_figure_db=None,
            noise_temperature_k=source.antenna_temperature_k,
            cumulative_gain_db=None,
            cumulative_noise_figure_db=None,
            cumulative_noise_temperature_k=None,
            contribution_k=source.antenna_temperature_k,
            contribution_percent=100.0 * source.antenna_temperature_k / t_sys if t_sys > 0 else 0.0,
            signal_dbm=source.signal_power_dbm,
            noise_dbm=source.noise_power_dbm,
            snr_db=source.snr_db,
        )
    ]
    for stage in chain.stages:
        rows.append(
            CascadeRow(
                point=stage.index,
                node_id=stage.node_id,
                label=stage.label,
                component=names.get(stage.node_id, stage.type_id),
                frequency_hz=stage.output_frequency_hz,
                gain_db=stage.gain_db,
                noise_figure_db=stage.noise_figure_db,
                noise_temperature_k=stage.noise_temperature_k,
                cumulative_gain_db=stage.cumulative_gain_db,
                cumulative_noise_figure_db=stage.cumulative_noise_figure_db,
                cumulative_noise_temperature_k=stage.cumulative_noise_temperature_k,
                contribution_k=stage.contribution_k,
                contribution_percent=100.0 * stage.contribution_fraction,
                signal_dbm=stage.signal_power_dbm,
                noise_dbm=stage.noise_power_dbm,
                snr_db=stage.snr_db,
            )
        )
    return rows


def cascade_csv(chain: ChainResult, component_names: Mapping[str, str] | None = None) -> str:
    """CSV text with plain ASCII numbers (spreadsheet friendly)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow([f"{c.header} ({c.unit})" if c.unit else c.header for c in COLUMNS])
    for row in cascade_rows(chain, component_names):
        cells: list[str] = []
        for column in COLUMNS:
            value = column.value(row)
            if value is None:
                cells.append("")
            elif column.numeric and isinstance(value, (int, float)):
                cells.append(f"{value:.{max(column.decimals, 0) + 2}f}" if column.decimals else str(value))
            else:
                cells.append(str(value))
        writer.writerow(cells)
    k = chain.kpis
    writer.writerow([])
    for key, value in (
        ("Composite NF (dB)", k.composite_noise_figure_db),
        ("Receiver noise temperature (K)", k.receiver_noise_temperature_k),
        ("System noise temperature (K)", k.system_noise_temperature_k),
        ("Total gain (dB)", k.total_gain_db),
        ("G/T (dB/K)", k.g_over_t_db_k),
        ("Noise bandwidth (Hz)", k.noise_bandwidth_hz),
        ("Input SNR (dB)", k.input_snr_db),
        ("Output SNR (dB)", k.output_snr_db),
        ("Output noise power (dBm)", k.output_noise_power_dbm),
    ):
        writer.writerow([key, f"{value:.6g}"])
    return buffer.getvalue()
