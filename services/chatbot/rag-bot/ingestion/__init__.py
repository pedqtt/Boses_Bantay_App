"""Ingest pipeline v2: parse -> clean -> structure -> chunk (-> enrich -> verify -> publish).

Session 1 covers the first four stages. Nothing here writes to the database.
"""
from .pipeline import PIPELINE_VERSION, build_document, document_rows

__all__ = ['PIPELINE_VERSION', 'build_document', 'document_rows']
