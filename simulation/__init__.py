"""Simulation infrastructure.

Deterministic clock, space environment, engineering event bus, fault injection
and the engine that advances every layer in a fixed, documented order. Kept
import-free so that ``import simulation.environment`` never pulls in the engine.
"""
