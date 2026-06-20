# Analog Circuit Intelligence Database (ACID)

A production-oriented platform for extracting and organizing **publicly available** analog and mixed-signal IC engineering knowledge from manufacturer documentation, public patent databases, and open-source repositories.

## Legal & Ethical Guidelines

**This platform is designed for legitimate engineering research only.**

### You MUST

- Crawl **only** publicly available manufacturer documentation and public engineering resources
- Respect `robots.txt`, site Terms of Service, rate limits, and copyright
- Use official APIs and feeds where available (GitHub API, USPTO PatentsView, etc.)
- Ensure you have the legal right to access and store any content you ingest
- Attribute sources and link back to original documentation

### You MUST NOT use this platform to

- Break paywalls or access restricted/subscription content without authorization
- Obtain or distribute leaks, unreleased datasheets, or confidential materials
- Collect trade secrets or circumvent access controls
- Violate copyright or semiconductor vendor licensing terms
- Scrape forums or communities in ways that violate their Terms of Service

Forum and community enrichment (e.g., Reddit) should use **official APIs** with proper authentication and rate limits. The README documents this intent; implement Reddit/RSS integrations only via permitted channels.

---

## Architecture

```
Internet → Crawler → PDF Downloader → OCR → LLM Parser (optional) → Extract
    → Validate → Deduplicate → PostgreSQL + Neo4j Graph + Qdrant Vectors → RAG
```

### Pipeline stages

| Stage | Module | Description |
|-------|--------|-------------|
| Crawl | `project/scrapers/` | Manufacturer & public source scrapers |
| Parse | `project/parsers/` | PDF, schematic, SPICE, OCR |
| Validate | `project/agents/validator.py` | Schema & quality checks |
| Dedupe | `project/agents/deduplicator.py` | Merge multi-source records |
| Store | `project/storage/` | PostgreSQL, Neo4j, Qdrant |
| Compose | `project/composer/` | Full build & incremental update |

### Supported manufacturers (public docs)

- Texas Instruments (`ti`)
- Analog Devices (`adi`)
- STMicroelectronics (`st`)
- NXP (`nxp`)
- Run-IC public index (`run-ic`)

### Product categories

LDO, Buck, Boost, Charge Pump, ADC, DAC, Comparator, OpAmp, Instrumentation Amp, PLL, Clock, Timer, PWM, Level Translator, Logic, GPIO Expander, LCD Controller, OLED Driver, LED Driver, USB PHY, Ethernet PHY, CAN, RS485, RS232, PMIC, DDR PHY, HBM PHY, Battery Charger, Audio Codec, AFE, RF Front End, Touch Controller, Motor Driver

---

## Quick Start

### 1. Install dependencies

```bash
cd "c:\Users\oojia\Analog Crawler"
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt
playwright install chromium   # optional, for JS-heavy pages
```

### 2. Configure

```bash
copy .env.example .env
# Edit .env with API tokens and storage URLs as needed
```

The platform runs **without external services** using in-memory fallbacks for PostgreSQL, Neo4j, and Qdrant when they are unavailable or disabled via `ENABLE_*=false`.

### 3. (Optional) Start databases

```bash
docker compose up -d
```

### 4. Run the pipeline

**Full build** — search and ingest from all manufacturers:

```bash
python project/composer/build_database.py -q LM358 -q "LDO regulator" --limit 3
```

**Single part crawl**:

```bash
python project/composer/build_database.py --part LM358 --mfr ti
```

**Incremental update** (only changed records):

```bash
python project/composer/incremental_update.py -q LM358 --limit 5
```

### Outputs

- `data/exports/products.json` — full product export
- `data/exports/graph_snapshot.json` — Neo4j graph snapshot (or in-memory fallback)
- `data/downloads/` — downloaded public PDFs
- `data/cache/incremental_state.json` — content hashes for incremental runs

---

## Project Structure

```
project/
  scrapers/       # ti, adi, st, nxp, run_ic, patents, github + base
  parsers/        # pdf, schematic, spice, image OCR
  models/         # product, circuit, package (Pydantic)
  storage/        # postgres, neo4j, qdrant adapters
  agents/         # crawler, validator, deduplicator, graph_builder
  composer/       # build_database.py, incremental_update.py
config.yaml
.env.example
docker-compose.yml
requirements.txt
```

---

## Product Schema

| Field | Description |
|-------|-------------|
| Product_ID | UUID primary key |
| Manufacturer | TI, ADI, ST, NXP, etc. |
| Category | Auto-classified from description |
| Subcategory | Finer classification |
| Package | Package type (e.g., SOIC-8) |
| Pins | Pin count |
| Voltage | Min/max supply range |
| Current | Max current |
| Frequency | Max switching/operating frequency |
| Application | Typical use case |
| Datasheet | Public datasheet URL |
| Reference Design | Evaluation board / ref design links |
| SPICE / IBIS | Public model file URLs |
| PCB / BOM | Layout and BOM links |
| Typical Circuit | Application schematic links |
| Images | Block diagram / package images |
| Forum Discussions | Public forum references |
| Patents | USPTO / Google Patents links |
| GitHub | Public repository references |
| Related Products | Cross-reference part numbers |

---

## Configuration

See `config.yaml` and `.env.example`. Key environment variables:

| Variable | Purpose |
|----------|---------|
| `GITHUB_TOKEN` | GitHub Search API (higher rate limits) |
| `USPTO_API_KEY` | PatentsView API key |
| `DATABASE_URL` | PostgreSQL connection |
| `NEO4J_URI` | Neo4j bolt URI |
| `QDRANT_URL` | Qdrant REST URL |
| `ENABLE_POSTGRES` | `false` for in-memory fallback |

---

## Graceful Degradation

The platform is designed to run end-to-end even when:

- PostgreSQL, Neo4j, or Qdrant are not running → in-memory stores
- Network is unavailable → structured stub records with example URLs
- GitHub token missing → public search stub links
- Tesseract not installed → OCR skipped with log message

---

## Extending the Platform

1. **Manufacturer scrapers** — extend `BaseScraper` in `project/scrapers/base.py`
2. **LLM parsing** — add an agent that consumes `PDFParseResult.text` and emits structured fields
3. **Embeddings** — replace hash-based vectors in `QdrantStore._embed_text` with sentence-transformers
4. **Community sources** — add Reddit/RSS modules using official APIs only

---

## License

Use responsibly. You are responsible for compliance with all applicable laws, vendor terms, and API policies when operating this software.
