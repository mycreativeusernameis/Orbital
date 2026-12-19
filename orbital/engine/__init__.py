"""Simulation engine: stage physics, cascade solver, KPIs, validation and spectra.

The engine is GUI-independent and can be exercised directly from tests or scripts::

    from orbital.components.registry import ComponentRegistry
    from orbital.presets import load_preset
    from orbital.engine.simulation import Simulator, SimulationRequest

    registry = ComponentRegistry.with_builtin_components()
    graph = load_preset("dual_conversion", registry)
    result = Simulator(registry).run(SimulationRequest(revision=1, graph=graph))
    print(result.primary.kpis.composite_noise_figure_db)
"""
