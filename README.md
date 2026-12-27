
AI-Based-Illegal-Deforestation-Detection
# AI-Based Illegal Deforestation Detection

A web application that detects forest-cover loss for any selected place, compares past and recent periods, and screens the loss to show which areas need verification.

## Features
- Place selection by map, hotspot, name or coordinates
- Yearly forest loss from 2001 to 2025
- GLAD-L alerts (30°N to 30°S)
- Past and present satellite imagery comparison
- Rule-based legality screening with evidence
- PDF, HTML, Excel and CSV reports

## Technology
Python, Streamlit, Google Earth Engine, Folium, Matplotlib

## Data sources
Hansen Global Forest Change, GLAD-L, WDPA, Nature Trace, ESA WorldCover, NASA FIRMS, Sentinel-2, Landsat

## How to run
1. `pip install -r requirements.txt`
2. Set your own project ID in `make_secrets.py`, then run `python make_secrets.py`
3. `streamlit run app.py`

## Limitations
The verdict is not a legal finding. The application cannot see permits, land titles or court orders, so flagged areas need field or document verification.
