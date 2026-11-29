"""Auditable post-ingestion analysis pipeline for Indian listed-company filings."""

from .orchestrator import analyze_ingestion_run

__all__ = ["analyze_ingestion_run"]
