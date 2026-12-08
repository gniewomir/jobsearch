"""MCP server exposing stored job offers to editor agents over stdio.

A third consumer next to the cli pipeline and the tui (ADR 0008):
agents browse offers and curate them (status changes) on live
database state. Tool wiring lives in main.py — build_server() maps
straight onto app/db's OfferRepository (ADR 0003); main() is the
composition root (ADR 0007).
"""

