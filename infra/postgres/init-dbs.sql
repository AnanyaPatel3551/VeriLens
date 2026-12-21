-- Initialize separate logical databases for VeriLens, LiteLLM, and Langfuse.
CREATE DATABASE litellm;
CREATE DATABASE langfuse;

\connect verilens
CREATE EXTENSION IF NOT EXISTS vector;
