from __future__ import annotations

from typing import Annotated, ClassVar

import pytest

from orbital.components.base import (
    SIGNAL_IN,
    SIGNAL_OUT,
    ComponentCategory,
    ComponentRole,
    PortSpec,
    StageDefinition,
)
from orbital.components.params import DB, ComponentParams, Param, ParameterError
from orbital.components.registry import ComponentRegistry
from orbital.core import units
from orbital.engine.simulation import SimulationRequest, Simulator
from orbital.engine.stage import ActiveStage, OperatingPoint, StageModel

REQUIRED_TYPES = {
    "antenna.rx", "passive.cable", "passive.tline", "amp.lna", "amp.rf", "conv.mixer",
    "osc.lo", "amp.if", "passive.bpf", "passive.attenuator",
}


def test_all_required_components_are_registered(registry) -> None:
    type_ids = {d.type_id for d in registry}
    assert REQUIRED_TYPES <= type_ids
    categories = {d.category for d in registry}
    assert categories == set(ComponentCategory)


def test_definitions_are_self_consistent(registry) -> None:
    for definition in registry:
        params = definition.default_params()
        names = [p.name for p in definition.ports]
        assert len(names) == len(set(names)), definition.type_id
        assert len(definition.summary(params)) <= 2
        for field in params.fields():
            assert field.label
        if definition.role is ComponentRole.STAGE:
            assert definition.signal_input is not None and definition.signal_output is not None


def test_parameter_ranges_and_cross_field_rules(registry) -> None:
    lna = registry.get("amp.lna").default_params()
    with pytest.raises(ParameterError, match="Noise Figure"):
        lna.with_value("noise_figure_db", -1.0)
    with pytest.raises(ParameterError, match="Unknown parameter"):
        lna.with_value("nonsense", 1.0)
    bpf = registry.get("passive.bpf").default_params()
    with pytest.raises(ParameterError, match="twice the center"):
        bpf.with_values(center_frequency_hz=70e6, bandwidth_hz=150e6)


def test_noise_temperature_view_round_trips(registry) -> None:
    field = registry.get("amp.lna").params_model.field("noise_figure_db")
    view = field.spec.linked
    assert view is not None
    assert view.to_view(0.6) == pytest.approx(42.96, abs=0.01)
    assert view.from_view(view.to_view(1.23)) == pytest.approx(1.23)


def test_tuning_recentres_frequency_dependent_components(registry) -> None:
    bpf = registry.get("passive.bpf")
    tuned = bpf.tune(bpf.default_params(), 70e6)
    assert tuned.center_frequency_hz == 70e6
    assert tuned.bandwidth_hz < 2 * 70e6
    assert registry.get("passive.cable").tune(registry.get("passive.cable").default_params(), 1e9) is None


# --- extensibility: a third-party component needs no engine change -------------------


class LimiterParams(ComponentParams):
    insertion_loss_db: Annotated[float, Param("Insertion Loss", DB, 0.0, 10.0)] = 0.5


class Limiter(StageDefinition[LimiterParams]):
    type_id: ClassVar[str] = "plugin.limiter"
    display_name: ClassVar[str] = "PIN Limiter"
    short_name: ClassVar[str] = "Limiter"
    category: ClassVar[ComponentCategory] = ComponentCategory.PASSIVE
    description: ClassVar[str] = "Receiver protection limiter."
    label_prefix: ClassVar[str] = "LIM"
    symbol: ClassVar[str] = "attenuator"
    params_model = LimiterParams
    ports: ClassVar[tuple[PortSpec, ...]] = (SIGNAL_IN, SIGNAL_OUT)

    def stage_model(self, params: LimiterParams, operating_point: OperatingPoint) -> StageModel:
        # modelled as a slightly noisy 'active' stage just to prove arbitrary models plug in
        nf = params.insertion_loss_db
        return ActiveStage(gain_db=-params.insertion_loss_db, noise_figure_db=nf)


def test_plugin_component_participates_in_simulation(builder) -> None:
    registry = ComponentRegistry.with_builtin_components(include_plugins=False)
    registry.register(Limiter)
    b = builder()
    b.registry = registry
    b.graph = type(b.graph)(registry)
    b.add("ant", "antenna.rx")
    b.add("lim", "plugin.limiter", insertion_loss_db=1.0)
    b.add("lna", "amp.lna")
    b.chain("ant", "lim", "lna")
    result = Simulator(registry).run(SimulationRequest(1, b.graph.copy()))
    stage = result.primary.stage_for("lim")
    assert stage is not None and stage.gain_db == pytest.approx(-1.0)
    lna_te = units.noise_figure_to_temperature(0.6)
    expected = units.noise_figure_to_temperature(1.0) + lna_te / units.db_to_linear(-1.0)
    assert result.primary.kpis.receiver_noise_temperature_k == pytest.approx(expected)
    with pytest.raises(ValueError, match="already registered"):
        registry.register(Limiter)
