# ORBITAL: Advanced Satellite Receiver & Noise Simulator

ORBITAL is a native desktop tool for designing satellite receive chains. You build the
chain on a canvas (antenna, cable, LNA, filters, mixers with their local oscillators, IF
amplifiers and measurement probes). As you edit, it recomputes the Friis cascade, system
noise temperature, G/T, SNR, signal levels, the frequency plan and a simulated
spectrum-analyser trace. All of this runs in a background thread, so the UI stays responsive.

## Running it

Requires Python 3.12+.

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"      # or: .venv/bin/pip install -r requirements.txt

.venv/bin/orbital                      # or: .venv/bin/python -m orbital
.venv/bin/orbital receiver.orbital     # open a saved receiver
.venv/bin/orbital --preset low_noise_receiver
```

ORBITAL starts with the *Dual Conversion* example loaded. It is developed and tested on
Linux (X11). The code is pure Python on Qt 6 with no platform-specific parts, so it should
also run on Windows and macOS, but those platforms have not been tested yet.

## Using it

| Area | What it does |
|---|---|
| **Components** (left) | Searchable library (Ctrl+F). Drag an item onto the canvas, or double-click it to place it in the centre. |
| **Canvas** (centre) | Drag from an output port to an input port to connect. Drop a component **onto a wire** to insert it: it is tuned to the carrier on that wire and downstream parts move to make room. Drag a connected input away to reroute or disconnect it. Right-click opens context menus. Press F1 for every shortcut. |
| **Inspector** (right) | Parameters of the selection. Fields accept units and SI prefixes (`11.7 GHz`, `70M`, `455 kHz`, `−3,5 dB`). Up/Down steps a value (Shift ×10). NF and noise temperature are linked. A mixer's LO and IF frequencies can be edited in its frequency plan, which retunes the driving oscillator. |
| **System Performance** | Composite NF, T_sys, output SNR, total gain, G/T and noise power. After an edit, each tile briefly shows the change. |
| **Analysis deck** | Spectrum analyser (choose the measurement point, span, RBW, averaging, max hold and freeze), noise-temperature build-up (each stage's share of T_sys) and the carrier/noise level diagram. |
| **Console / Problems / Cascade** | Log, validation findings (double-click one to jump to the component) and the stage-by-stage cascade table. Export the table with Ctrl+E (CSV). |

Edits are undoable (Ctrl+Z / Ctrl+Shift+Z). Recalculation is live and debounced. Pause it
with F6 (edits queue up) and force a recalculation with F5. The **Examples** menu holds the
five presets: Basic Single Conversion, Single Conversion with LNA, Dual Conversion, High
Front-End Loss and Low Noise Receiver. Receivers are saved as readable JSON (`*.orbital`).

## Model

Internally every quantity is SI (W, K, Hz). dB values appear only at the edges, and names
carry their unit (`gain_db`, `noise_temperature_k`, `frequency_hz`).

- **Stages.** The noise factor is F = 1 + T_e/T₀ with T₀ = 290 K. A passive part with loss
  L at physical temperature T_phys has G = 1/L and T_e = (L − 1)·T_phys, so a lossy line at
  290 K has NF = loss.
- **Cascade (Friis).** T_e,rx = T_e1 + T_e2/G1 + T_e3/(G1·G2) + … Each term is reported as
  the stage's contribution to T_sys. The antenna temperature is kept separate from the
  receiver temperature: T_sys = T_ant + T_e,rx and G/T = G_ant − 10·log₁₀ T_sys.
- **Bandwidth and SNR.** The noise bandwidth B is the smaller of the channel bandwidth and
  the narrowest filter ENBW in the path. Noise power is N = k·T·B·G. Input SNR uses k·T_ant·B
  at the antenna terminals; output SNR uses the cascaded signal and noise.
- **Frequency conversion.** Mixers are single-sideband converters driven by an oscillator
  wired to their LO port. The frequency plan (single and dual conversion), LO presence and
  LO drive level are validated. The image frequency and the rejection ahead of the mixer are
  reported.
- **Spectrum.** The analyser trace is computed from the model: a raised-cosine carrier over
  the noise floor at the chosen point, seen through a Gaussian RBW filter. The animated
  fluctuation (Gamma-distributed video averaging) is display-only. All numbers come from
  the deterministic model.

**Not modelled:** image-noise folding, compression (output level is only checked against
P1dB), impedance mismatch/VSWR, phase noise and intermodulation. The analysis is a
spot-frequency cascade at the carrier, with band-limited responses for filters and
amplifiers.

## Architecture

```
orbital/
  core/           units, formatting, typed errors and issues (pure Python)
  components/     component definitions, Pydantic parameter models, registry/discovery
  topology/       directed graph, connection rules, validation, JSON serialisation
  engine/         stage models, Friis/noise/signal maths, solver, spectrum, cascade report
  presets/        the five example receivers (JSON)
  application/    Qt services: document + undo commands, worker-thread simulation
                  controller, preferences, logging bridge
  gui/            main window, canvas (QGraphicsScene/View), panels, dialogs, theme
  visualization/  PyQtGraph charts: spectrum analyser, noise build-up, level diagram
```

Dependencies point downwards only. `core`, `components`, `topology` and `engine` never
import Qt, so the engine can be scripted and tested on its own:

```python
from orbital.components.registry import ComponentRegistry
from orbital.engine.simulation import SimulationRequest, Simulator
from orbital.presets import load_preset

registry = ComponentRegistry.with_builtin_components()
result = Simulator(registry).run(SimulationRequest(1, load_preset("dual_conversion", registry)))
print(result.primary.kpis.composite_noise_figure_db)
```

The GUI changes the model only through the document's undoable commands. The simulation
controller debounces changes, copies the graph and solves it on a worker thread. Results
come back as immutable objects. A parameter edit updates the affected items and never
rebuilds the scene.

## Adding components

A component is a definition class plus a Pydantic parameter model. The inspector, canvas
card, validation and serialisation all come from that declaration:

```python
from typing import Annotated, ClassVar

from orbital.components.base import SIGNAL_IN, SIGNAL_OUT, ComponentCategory, PortSpec, StageDefinition
from orbital.components.params import DB, ComponentParams, Param, PhysicalTemperatureK
from orbital.components.registry import component
from orbital.engine.stage import FlatLoss, OperatingPoint, StageModel


class IsolatorParams(ComponentParams):
    insertion_loss_db: Annotated[float, Param("Insertion Loss", DB, 0.0, 3.0, step=0.1)] = 0.4
    physical_temperature_k: PhysicalTemperatureK = 290.0


@component
class Isolator(StageDefinition[IsolatorParams]):
    type_id: ClassVar[str] = "acme.isolator"
    display_name: ClassVar[str] = "Isolator"
    short_name: ClassVar[str] = "Isolator"
    category: ClassVar[ComponentCategory] = ComponentCategory.PASSIVE
    description: ClassVar[str] = "Ferrite isolator: small loss, protects the LNA input."
    label_prefix: ClassVar[str] = "ISO"
    symbol: ClassVar[str] = "isolator"  # unknown symbols get a generic glyph
    params_model = IsolatorParams
    ports: ClassVar[tuple[PortSpec, ...]] = (SIGNAL_IN, SIGNAL_OUT)

    def stage_model(self, params: IsolatorParams, operating_point: OperatingPoint) -> StageModel:
        return FlatLoss(physical_temperature_k=params.physical_temperature_k, loss_db=params.insertion_loss_db)
```

Built-in components in `orbital/components/` are discovered automatically through the
`@component` marker. A separate package can publish its components through the
`orbital.components` entry-point group:

```toml
[project.entry-points."orbital.components"]
isolator = "acme_rf.isolator:Isolator"
```

## Tests

```bash
.venv/bin/python -m pytest
```

The engine tests (units, stage models, Friis against hand calculations, validation,
serialisation, presets, spectrum, cascade report, input parsing) run without Qt. The GUI
tests run the real main window on Qt's offscreen platform. They cover inspector edits with
undo, rejection of invalid input, drag-and-drop from the library onto a wire and onto empty
canvas, wire dragging (connect, reroute, disconnect), pause/resume, every preset,
save/reopen, the settings dialog and the empty state.
