# Google Scholar Crawler

**Author:** pienness

A Python tool for scraping academic paper information from Google Scholar, with support for year filtering, citation filtering, and incremental CSV export.

## Features

- 🔍 Search Google Scholar with custom queries
- 📅 Filter by publication year range
- 📊 Filter by minimum citation count
- 💾 Incremental CSV export (data saved per page, no data loss on interruption)
- 🔄 Resume from specific page if interrupted
- 🌐 Proxy support
- 📝 Optional DOI enrichment via Crossref API

## Installation

### 1. Create conda environment (recommended)

```bash
conda create -n scholar_crawler python=3.10
conda activate scholar_crawler
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

## Usage

### Basic Command

```bash
python scholar_crawler.py --query "YOUR_SEARCH_QUERY" --output result.csv
```

### Full Command with All Options

```bash
python scholar_crawler.py \
    --query "YOUR_SEARCH_QUERY" \
    --year-from 2020 \
    --year-to 2024 \
    --min-citations 1 \
    --start-page 1 \
    --max-pages 100 \
    --delay 10 \
    --output result.csv
```

## Command Line Arguments

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `--query` | str | **Required** | Search query for Google Scholar |
| `--year-from` | int | None | Start year filter (e.g., 2020) |
| `--year-to` | int | None | End year filter (e.g., 2024) |
| `--min-citations` | int | 1 | Minimum citation count (0 = no filter) |
| `--start-page` | int | 1 | Starting page number |
| `--max-pages` | int | 20 | Maximum pages to scrape |
| `--delay` | float | 6.0 | Delay between requests (seconds) |
| `--output` | str | scholar_2025plus.csv | Output CSV file path |
| `--proxy` | str | None | Proxy URL (e.g., http://127.0.0.1:7890) |
| `--with-doi` | flag | False | Enable DOI enrichment via Crossref |
| `--mailto` | str | None | Email for Crossref API User-Agent |
| `--lang` | str | zh-CN | Language for Google Scholar |

## Query Examples

### Simple keyword search
```bash
--query "machine learning"
```

### Boolean operators (AND, OR)
```bash
--query '"deep learning" AND "neural network"'
```

### Complex query with multiple terms
```bash
--query '("cancer" OR "tumor") AND ("treatment" OR "therapy") AND "clinical trial"'
```

### Wildcard search
```bash
--query "immun* AND vaccin*"
```

## Examples

### Scrape papers from 2024 with at least 1 citation
```bash
python scholar_crawler.py --query "artificial intelligence" --year-from 2024 --year-to 2024 --max-pages 100 --delay 10 --output ai_2024.csv
```

### Scrape papers from 2020-2023, resume from page 50
```bash
python scholar_crawler.py --query "deep learning" --year-from 2020 --year-to 2023 --start-page 50 --max-pages 50 --delay 10 --output dl_2020_2023.csv
```

### Scrape all papers (no citation filter)
```bash
python scholar_crawler.py --query "blockchain" --min-citations 0 --max-pages 50 --output blockchain_all.csv
```

### Using proxy
```bash
python scholar_crawler.py --query "quantum computing" --proxy http://127.0.0.1:7890 --output quantum.csv
```

## Output Format

The output CSV file contains the following columns:

| Column | Description |
|--------|-------------|
| 文章名称 | Paper title |
| DOI号 | DOI (if available) |
| 发表时间 | Publication year |
| 发表刊物 | Journal/Publication venue |
| 作者 | Authors |

## Tips

1. **Avoid getting blocked:** Use `--delay 10` or higher to reduce request frequency.

2. **Google Scholar limits:** Each search query can only access up to ~1000 results (~100 pages). To get more data, split by year:
   ```bash
   python scholar_crawler.py --query "..." --year-from 2024 --year-to 2024 --output result_2024.csv
   python scholar_crawler.py --query "..." --year-from 2023 --year-to 2023 --output result_2023.csv
   ```

3. **Resume after interruption:** If scraping stops at page N, use `--start-page N` to continue.

4. **Use VPN/Proxy:** Switch VPN nodes if you get blocked.

## License

MIT License

## Disclaimer

This tool is for academic research purposes only. Please respect Google Scholar's terms of service and use responsibly.
