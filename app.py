import io, json, base64, datetime, hashlib, html as _html
import requests
from PIL import Image, ImageDraw, ImageFont
from concurrent.futures import ThreadPoolExecutor
import ee, folium, folium.plugins, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import streamlit as st
from streamlit_folium import st_folium
from geopy.geocoders import Nominatim

st.set_page_config(page_title="Forest Watch", page_icon="🌳", layout="wide")
st.markdown("""<style>
.block-container{padding-top:1.4rem;max-width:1250px}
.hero{background:linear-gradient(120deg,#0b3d2e 0%,#146b4b 55%,#2a9d6a 100%);border-radius:18px;padding:26px 32px;color:#fff;margin-bottom:16px}
.hero .t{font-size:2.2rem;font-weight:800;line-height:1.15}
.hero .s{margin:6px 0 14px;opacity:.92;font-size:1.02rem}
.chip{display:inline-block;background:rgba(255,255,255,.16);border-radius:999px;padding:5px 13px;margin:0 8px 6px 0;font-size:.82rem}
.place{font-size:1.5rem;font-weight:700;margin:4px 0 8px}
.vbanner{padding:14px 18px;border-radius:14px;color:#fff;font-weight:700;font-size:1.1rem;margin-bottom:10px}
.vcard{border-left:6px solid;border-radius:10px;padding:10px 14px;margin:8px 0;background:rgba(128,128,128,.10)}
.vcard b{display:block;margin-bottom:2px}
[data-testid="stMetric"]{background:rgba(46,204,113,.08);border:1px solid rgba(46,204,113,.32);border-radius:14px;padding:14px 16px}
.stTabs [data-baseweb="tab"]{font-weight:600;font-size:1rem}
</style>""", unsafe_allow_html=True)

HOTSPOTS = {
    "Wayanad, Kerala, India": (11.685, 76.132),
    "Kodagu, Karnataka, India": (12.42, 75.74),
    "Rondonia, Brazil": (-10.8, -62.9),
    "Altamira, Para, Brazil": (-3.2, -52.2),
    "Chiquitania, Bolivia": (-16.5, -61.5),
    "Gran Chaco, Paraguay": (-22.5, -59.5),
    "Kisangani, DR Congo": (0.52, 25.19),
    "Mbandaka, DR Congo": (0.05, 18.26),
    "Palangka Raya, Indonesia": (-2.21, 113.92),
    "Riau, Sumatra, Indonesia": (0.5, 101.45),
    "Sabah, Borneo, Malaysia": (4.96, 117.8),
    "Masoala, Madagascar": (-15.5, 50.2),
    "Portland, Oregon, USA (no alert coverage)": (45.52, -122.68),
}
WC_NAMES = {10: "Tree cover", 20: "Shrubland", 30: "Grassland", 40: "Cropland", 50: "Built-up", 60: "Bare / sparse",
            70: "Snow / ice", 80: "Water", 90: "Wetland", 95: "Mangroves", 100: "Moss / lichen"}
WC_COLORS = {10: "#006400", 20: "#ffbb22", 30: "#d4d400", 40: "#f096ff", 50: "#fa0000", 60: "#b4b4b4",
             70: "#d0d0d0", 80: "#0064c8", 90: "#0096a0", 95: "#00cf75", 100: "#fae6a0"}
LS_SETS = [("LANDSAT/LT05/C02/T1_L2", ["SR_B3", "SR_B2", "SR_B1", "SR_B4", "SR_B5"]),
           ("LANDSAT/LE07/C02/T1_L2", ["SR_B3", "SR_B2", "SR_B1", "SR_B4", "SR_B5"]),
           ("LANDSAT/LC08/C02/T1_L2", ["SR_B4", "SR_B3", "SR_B2", "SR_B5", "SR_B6"]),
           ("LANDSAT/LC09/C02/T1_L2", ["SR_B4", "SR_B3", "SR_B2", "SR_B5", "SR_B6"])]
MODE_NAT = "Natural colour"
MODE_VEG = "Vegetation view (green = forest, red = cleared)"
VEG_VIS = {"bands": ["V"], "min": -0.2, "max": 0.9,
           "palette": ["1f78b4", "b10026", "e31a1c", "ff7f00", "ffd700", "a6d96a", "1a9850", "006400"]}
VEG_LEGEND = [("#e31a1c", "Cleared / bare"), ("#ffd700", "Sparse"), ("#a6d96a", "Regrowth / farm"),
              ("#1a9850", "Dense forest"), ("#1f78b4", "Water")]
SEVCOL = {"illegal": "#c0392b", "verify": "#d98b00", "permitted": "#2e7d32", "none": "#6b7280"}

@st.cache_resource
def init_ee():
    info = dict(st.secrets["gee"])
    if "private_key" in info:
        creds = ee.ServiceAccountCredentials(info["client_email"], key_data=json.dumps(info))
    else:
        from google.oauth2.credentials import Credentials
        creds = Credentials(None, refresh_token=info["refresh_token"].strip(),
                            token_uri="https://oauth2.googleapis.com/token",
                            client_id=info["client_id"].strip(),
                            client_secret=info["client_secret"].strip())
    ee.Initialize(creds, project=info["project_id"].strip())
    return True

@st.cache_resource
def load_hansen():
    for aid in ["UMD/hansen/global_forest_change_2025_v1_13",
                "UMD/hansen/global_forest_change_2024_v1_12"]:
        try:
            ee.data.getAsset(aid)
            return ee.Image(aid), (2025 if "2025" in aid else 2024)
        except Exception:
            pass
    raise RuntimeError("Hansen dataset not available")

init_ee()
HANSEN, LAST = load_hansen()
GLAD = ee.ImageCollection("projects/glad/alert/UpdResult")
NF = ee.ImageCollection("projects/nature-trace/assets/forest_typology/natural_forest_2020_v1_0_collection")
NAT_T = 130
STATUS_OK = ["Designated", "Inscribed", "Established"]
SEV = {"none": 0, "permitted": 1, "verify": 2, "illegal": 3}
LABELS = {"strict": "Strict protected area", "other": "Other protected area",
          "outside": "Outside protected areas"}

@st.cache_data(show_spinner=False)
def geocode(name):
    g = Nominatim(user_agent="forest-watch-reva").geocode(name)
    if g is None:
        raise ValueError("Place not found: " + name)
    return g.latitude, g.longitude, g.address

@st.cache_data(show_spinner=False)
def reverse_name(lat, lon):
    try:
        g = Nominatim(user_agent="forest-watch-reva", timeout=8).reverse((lat, lon), zoom=10, language="en")
        if g:
            a = g.raw.get("address", {})
            first = next((a[k] for k in ("city", "town", "village", "municipality", "county", "state_district") if a.get(k)), None)
            out = [x for x in (first, a.get("state"), a.get("country")) if x]
            if out:
                return ", ".join(out)
            return g.address
    except Exception:
        pass
    return "Selected point (%.3f, %.3f)" % (lat, lon)

def make_region(lat, lon, km):
    return ee.Geometry.Point([lon, lat]).buffer(km * 1000)

def tile_url(image, vis):
    return image.getMapId(vis)["tile_fetcher"].url_format

def hansen_yearly(region, scale=30):
    tc = HANSEN.select("treecover2000").gte(30)
    img = ee.Image.pixelArea().divide(1e4).updateMask(tc).addBands(HANSEN.select("lossyear").unmask(0))
    res = img.reduceRegion(ee.Reducer.sum().group(groupField=1, groupName="year"),
                           region, scale, maxPixels=1e10, bestEffort=True).getInfo()
    allg = {int(g["year"]): g["sum"] for g in res["groups"]}
    out = {2000 + y: v for y, v in allg.items() if y > 0}
    return dict(sorted(out.items())), sum(allg.values())

def landcover(region, scale=60):
    wc = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map")
    h = wc.reduceRegion(ee.Reducer.frequencyHistogram(), region, scale, maxPixels=1e10, bestEffort=True).getInfo().get("Map") or {}
    tot = sum(h.values()) or 1
    return {int(float(k)): v / tot * 100 for k, v in h.items()}

def pa_list(region):
    fc = (ee.FeatureCollection("WCMC/WDPA/current/polygons").filterBounds(region)
          .filter(ee.Filter.inList("STATUS", STATUS_OK)))
    feats = fc.limit(30).getInfo().get("features", [])
    seen, rows = set(), []
    for f in feats:
        p = f.get("properties", {})
        nm = p.get("NAME")
        if nm in seen:
            continue
        seen.add(nm)
        rows.append({"Name": nm, "Type": p.get("DESIG_ENG"), "IUCN category": p.get("IUCN_CAT"),
                     "Status": p.get("STATUS"), "Since": p.get("STATUS_YR"), "Reported area (km2)": p.get("REP_AREA")})
    return rows

NAMES = ["R", "G", "B", "N", "S"]

def _months(col, m1, m2):
    return col if (m1, m2) == (1, 12) else col.filter(ee.Filter.calendarRange(m1, m2, "month"))

def _ls_build(region, lo, hi, sets, cloud, m1, m2, nat):
    cols = None
    for cid, bn in sets:
        def prep(i, bn=bn):
            qa = i.select("QA_PIXEL")
            ok = (qa.bitwiseAnd(30).eq(0).And(qa.rightShift(8).bitwiseAnd(3).lt(2))
                  .And(qa.rightShift(10).bitwiseAnd(3).lt(2)).And(i.select("QA_RADSAT").eq(0)))
            x = i.select(bn, NAMES).multiply(0.0000275).add(-0.2).clamp(0, 1)
            if nat:
                return x.select(["R", "G", "B"]).updateMask(ok)
            return x.normalizedDifference(["N", "R"]).rename("V").updateMask(ok)
        c = _months(ee.ImageCollection(cid).filterBounds(region).filterDate(f"{lo}-01-01", f"{hi + 1}-01-01"), m1, m2)
        c = c.filter(ee.Filter.lt("CLOUD_COVER", cloud)).map(prep)
        cols = c if cols is None else cols.merge(c)
    if cols.size().getInfo() == 0:
        return None
    return cols.median() if nat else cols.reduce(ee.Reducer.percentile([75])).rename("V")

def ls_composite(region, year, m1, m2, nat):
    lo = year - 1 if year <= 2012 else year
    hi = year + 1 if year <= 2012 else year
    img = None
    if 2004 <= year <= 2011:
        img = _ls_build(region, lo, hi, LS_SETS[:1], 60, m1, m2, nat)    # Landsat 5 only: Landsat 7 has stripe gaps after 2003
    if img is None:
        img = _ls_build(region, lo, hi, LS_SETS, 60, m1, m2, nat)
    if img is None:
        return None, ""
    if year <= 2012:                                                      # fill cloud gaps from a wider window (older years only)
        fb = _ls_build(region, lo - 1, hi + 1, LS_SETS, 85, m1, m2, nat)
        if fb is not None:
            img = img.unmask(fb)
    return img, "Landsat, 30 m, %s" % (str(year) if lo == hi else "%d-%d composite" % (lo, hi))

def s2_composite(region, year, m1, m2, nat):
    cs = ee.ImageCollection("GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED")
    col = _months(ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterBounds(region)
                  .filterDate(f"{year}-01-01", f"{year + 1}-01-01"), m1, m2)
    col = col.filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 70)).linkCollection(cs, ["cs_cdf"])
    if col.size().getInfo() == 0:
        return None, ""
    def prep(i):
        ok = i.select("cs_cdf").gte(0.6)
        if nat:
            return i.select(["B4", "B3", "B2"], ["R", "G", "B"]).divide(10000).clamp(0, 1).updateMask(ok)
        return i.normalizedDifference(["B8", "B4"]).rename("V").updateMask(ok)
    m = col.map(prep)
    img = m.median() if nat else m.reduce(ee.Reducer.percentile([75])).rename("V")
    return img, "Sentinel-2, 10 m, %d" % year

def composite(region, year, like, m1, m2, nat):
    return s2_composite(region, year, m1, m2, nat) if (year >= 2019 and not like) else ls_composite(region, year, m1, m2, nat)

def stretch(img, region, bands):
    r = img.select(bands).reduceRegion(ee.Reducer.percentile([2, 95]), region, 120, maxPixels=1e9, bestEffort=True).getInfo()
    lo = [r.get(b + "_p2") for b in bands if r.get(b + "_p2") is not None]
    hi = [r.get(b + "_p95") for b in bands if r.get(b + "_p95") is not None]
    return (min(lo) if lo else 0.0), (max(hi) if hi else 0.25)

def fetch_thumb(img, region, vis):
    for dim in (1100, 700, 500):
        try:
            url = img.getThumbURL({**vis, "region": region.bounds(), "dimensions": dim, "format": "png"})
            r = requests.get(url, timeout=150)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
                return r.content
        except Exception:
            pass
    return None

def decorate(raw, title, legend):
    if raw is None:
        return None
    src = Image.open(io.BytesIO(raw)).convert("RGBA")
    im = Image.new("RGB", src.size, (45, 45, 45)); im.paste(src, mask=src.split()[3])
    fs = max(14, im.width // 50)
    try:
        font = ImageFont.load_default(size=fs)
    except TypeError:
        font = ImageFont.load_default()
    meas = ImageDraw.Draw(im)
    places, x, row = [], 12, 0
    for col, lab in (legend or []):
        w = fs + 6 + int(meas.textlength(lab, font=font)) + 18
        if x + w > im.width and x > 12:
            x, row = 12, row + 1
        places.append((x, row, col, lab)); x += w
    rowh = int(fs * 1.6)
    bar = (row + 1) * rowh + int(fs * 0.5) if legend else 0
    out = Image.new("RGB", (im.width, im.height + bar), (20, 20, 20)); out.paste(im, (0, 0))
    dr = ImageDraw.Draw(out, "RGBA")
    tw = dr.textlength(title, font=font)
    dr.rectangle([8, 8, 8 + tw + 18, 8 + fs * 1.6], fill=(0, 0, 0, 170))
    dr.text((17, 10), title, fill="white", font=font)
    for x, r, col, lab in places:
        y = im.height + int(fs * 0.4) + r * rowh
        dr.rectangle([x, y, x + fs, y + fs], fill=col, outline="white")
        dr.text((x + fs + 6, y - 1), lab, fill="white", font=font)
    buf = io.BytesIO(); out.save(buf, format="PNG")
    return buf.getvalue()

def glad_year_image(region, y):
    col = (GLAD.filterBounds(region)
           .filter(ee.Filter.listContains("system:band_names", f"conf{y}")))
    if col.size().getInfo() == 0:
        return None
    return col.select([f"conf{y}", f"alertDate{y}"]).mosaic()

def glad_prepare(region):
    return glad_year_image(region, datetime.date.today().year - 2000)

def glad_parts(img, y):
    conf = img.select(f"conf{y}").unmask(0)
    date = img.select(f"alertDate{y}").unmask(0)
    alert = conf.gte(2).And(HANSEN.select("treecover2000").unmask(0).gte(30))
    return alert, date

def glad_stats(region, img, scale=30):
    today = datetime.date.today(); yr = today.year; y = yr - 2000
    if img is None:
        return {"covered": False, "year": yr, "total": 0.0, "last90": 0.0, "monthly": {}}
    alert, date = glad_parts(img, y)
    ha = ee.Image.pixelArea().divide(1e4)
    doy = today.timetuple().tm_yday
    recent = alert.And(date.gte(max(1, doy - 90))).And(date.lte(doy))
    month = date.subtract(1).divide(30.4375).floor().add(1).toInt()
    both = ee.Image.cat([ha.rename("a"), ha.multiply(recent).rename("r"), month.rename("m")]).updateMask(alert)
    g = both.reduceRegion(ee.Reducer.sum().repeat(2).group(groupField=2, groupName="m"),
                          region, scale, maxPixels=1e10, bestEffort=True).getInfo()
    monthly = {int(r["m"]): r["sum"][0] for r in g["groups"]}
    return {"covered": True, "year": yr, "total": sum(monthly.values()),
            "last90": sum(r["sum"][1] for r in g["groups"]), "monthly": monthly}

def zone_masks(region):
    wdpa = (ee.FeatureCollection("WCMC/WDPA/current/polygons").filterBounds(region)
            .filter(ee.Filter.inList("STATUS", STATUS_OK)))
    strict_fc = wdpa.filter(ee.Filter.Or(
        ee.Filter.inList("IUCN_CAT", ["Ia", "Ib", "II"]),
        ee.Filter.stringContains("DESIG_ENG", "National Park"),
        ee.Filter.stringContains("DESIG_ENG", "Sanctuary")))
    def to_mask(fc):
        return (fc.map(lambda f: f.set("one", 1)).reduceToImage(["one"], ee.Reducer.first())
                .unmask(0).gt(0))
    s = to_mask(strict_fc); a = to_mask(wdpa)
    return {"strict": s, "other": a.And(s.Not()), "outside": a.Not()}, wdpa, strict_fc

def legal_analysis(region, b0, b1, alerts_img, scale=30):
    zones, wdpa, strict_fc = zone_masks(region)
    tc = HANSEN.select("treecover2000").unmask(0).gte(30)
    ly = HANSEN.select("lossyear").unmask(0)
    lossB = tc.And(ly.gte(b0 - 2000)).And(ly.lte(b1 - 2000))
    nat = NF.filterBounds(region).mosaic().select("B0").unmask(0).gte(NAT_T)
    wc = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map")
    farm = wc.eq(40).Or(wc.eq(50))
    alert = alerts_img.unmask(0).gt(0) if alerts_img is not None else ee.Image(0)
    ha = ee.Image.pixelArea().divide(1e4)
    fire_loss = ee.Image(0)
    for y in range(b0, b1 + 1):
        fy = (ee.ImageCollection("FIRMS").filterDate(f"{y}-01-01", f"{y + 1}-01-01")
              .select("confidence").max().unmask(0).gte(50))
        fire_loss = fire_loss.Or(lossB.And(ly.eq(y - 2000)).And(fy))
    bands = []
    for z, zm in zones.items():
        bands += [ha.multiply(lossB.And(zm).And(nat)).rename(f"{z}_nat"),
                  ha.multiply(lossB.And(zm).And(nat.Not())).rename(f"{z}_non"),
                  ha.multiply(lossB.And(zm).And(nat.Not()).And(farm)).rename(f"{z}_farm"),
                  ha.multiply(alert.And(zm)).rename(f"{z}_alert"),
                  ha.multiply(fire_loss.And(zm)).rename(f"{z}_fire")]
    res = ee.Image.cat(bands).reduceRegion(ee.Reducer.sum(), region, scale,
                                           maxPixels=1e10, bestEffort=True).getInfo()
    out = {}
    for z in zones:
        r = {k: (res.get(f"{z}_{k}") or 0.0) for k in ["nat", "non", "farm", "alert", "fire"]}
        tot = r["nat"] + r["non"]
        fshare = r["fire"] / tot if tot > 0 else 0.0
        if tot + r["alert"] < 1:
            sev, text = "none", "No notable loss"
        elif z == "strict":
            if fshare >= 0.5:
                sev, text = "verify", "NEEDS VERIFICATION: loss inside a strictly protected area, but %.0f%% coincides with fire hotspots (likely fire damage)" % (fshare * 100)
            else:
                sev, text = "illegal", "LIKELY ILLEGAL: loss/alerts inside a strictly protected area"
        elif z == "other":
            sev = "verify"
            text = ("NEEDS VERIFICATION (high priority): natural forest lost inside a reserve/protected forest"
                    if r["nat"] >= 1 else "NEEDS VERIFICATION: loss inside a protected area, mostly not natural forest")
        else:
            share = r["nat"] / tot if tot else 0.0
            if share < 0.3:
                sev, text = "permitted", "LOWER CONCERN: only %.0f%% of the loss was natural forest (plantation/crops likely); permits not checked" % (share * 100)
            else:
                sev, text = "verify", "NEEDS VERIFICATION (priority): %.0f%% of the loss was natural forest outside protected areas; check felling permit/land title" % (share * 100)
        if z != "strict" and fshare >= 0.2 and tot >= 1:
            text += " [%.0f%% fire-linked]" % (fshare * 100)
        out[z] = (r, sev, text)
    layers = {"nat_loss": (lossB.And(nat).selfMask(), {"palette": ["ff0000"]}),
              "non_loss": (lossB.And(nat.Not()).selfMask(), {"palette": ["ffa500"]}),
              "pa": (ee.Image().byte().paint(wdpa, 1, 2).selfMask(), {"palette": ["3399ff"]}),
              "strict": (ee.Image().byte().paint(strict_fc, 1, 2).selfMask(), {"palette": ["ffffff"]})}
    return out, layers

def run_parallel(jobs):
    try:
        with ThreadPoolExecutor(len(jobs)) as ex:
            futs = [ex.submit(*j) for j in jobs]
            return [f.result() for f in futs]
    except Exception:
        return [j[0](*j[1:]) for j in jobs]

@st.cache_data(ttl=10800, show_spinner=False, max_entries=40)
def analyse_cached(lat, lon, addr, radius, a, b, scale):
    region = make_region(lat, lon, radius)
    img = glad_prepare(region)
    alert_img = glad_parts(img, datetime.date.today().year - 2000)[0].selfMask() if img is not None else None
    (yearly, tc2000), al, (legal, imgs), lc, pas = run_parallel([
        (hansen_yearly, region, scale),
        (glad_stats, region, img, scale),
        (legal_analysis, region, b[0], b[1], alert_img, scale),
        (landcover, region, max(scale, 60)),
        (pa_list, region)])
    imgs["loss"] = (HANSEN.select("lossyear").selfMask(),
                    {"min": 1, "max": LAST - 2000, "palette": ["ffff00", "ff9900", "ff0000", "800080"]})
    if alert_img is not None:
        imgs["alerts"] = (alert_img, {"palette": ["00ffff"]})
    keys = list(imgs)
    base = HANSEN.select("treecover2000").unmask(0).visualize(min=0, max=100, palette=["1a1a1a", "0f3d12", "2e8b2e"])
    ov = base
    for k in ("non_loss", "nat_loss", "pa", "strict", "alerts"):
        if k in imgs:
            ov = ov.blend(imgs[k][0].visualize(min=0, max=1, **imgs[k][1]))
    res = run_parallel([(tile_url, imgs[k][0], imgs[k][1]) for k in keys] + [(fetch_thumb, ov, region, {})])
    urls, raw_map = res[:-1], res[-1]
    layers = dict(zip(keys, urls))
    if "alerts" not in layers:
        layers["alerts"] = None
    d = {"addr": addr, "lat": lat, "lon": lon, "radius": radius, "a": a, "b": b,
         "yearly": yearly, "tc2000": tc2000, "alerts": al, "legal": legal, "layers": layers,
         "landcover": lc, "protected": pas}
    d["map_png"] = decorate(raw_map, "Forest cover 2000 (green) with loss %d-%d and protected areas" % tuple(b),
                            [("#ff0000", "Natural forest lost"), ("#ffa500", "Other tree cover lost"), ("#3399ff", "Protected area"),
                             ("#ffffff", "Strictly protected"), ("#00ffff", "Alerts this year")])
    return d

@st.cache_data(ttl=10800, show_spinner=False, max_entries=20)
def imagery_cached(lat, lon, radius, y1, y2, mode, like, hl, m1, m2):
    region = make_region(lat, lon, radius)
    nat = mode == MODE_NAT
    (i1, l1), (i2, l2) = composite(region, y1, like, m1, m2, nat), composite(region, y2, like, m1, m2, nat)
    if i1 is None or i2 is None:
        return {"error": "No usable satellite images found for %d." % (y1 if i1 is None else y2)}
    same = False
    if mode == MODE_VEG:
        v1 = v2 = VEG_VIS; same = True
    else:
        (lo1, hi1), (lo2, hi2) = run_parallel([(stretch, i1, region, ["R", "G", "B"]), (stretch, i2, region, ["R", "G", "B"])])
        v1 = {"bands": ["R", "G", "B"], "min": lo1, "max": hi1, "gamma": 1.4}
        v2 = {"bands": ["R", "G", "B"], "min": lo2, "max": hi2, "gamma": 1.4}
    hl_col = "ff00ff" if mode == MODE_VEG else "ff0000"
    if hl:
        ly = HANSEN.select("lossyear").unmask(0)
        lost = HANSEN.select("treecover2000").unmask(0).gte(30).And(ly.gt(y1 - 2000)).And(ly.lte(y2 - 2000))
        p2 = i2.visualize(**v2).blend(lost.selfMask().visualize(min=0, max=1, palette=[hl_col], opacity=0.65))
        v2t = {}
    else:
        p2, v2t = i2, v2
    u1, u2, r1, r2 = run_parallel([(tile_url, i1, v1), (tile_url, p2, v2t), (fetch_thumb, i1, region, v1), (fetch_thumb, p2, region, v2t)])
    leg = list(VEG_LEGEND) if mode == MODE_VEG else []
    leg2 = leg + ([("#" + hl_col, "Lost %d-%d (Hansen)" % (y1 + 1, y2))] if hl else [])
    leg = leg or None; leg2 = leg2 or None
    return {"u1": u1, "u2": u2, "l1": l1, "l2": l2, "same": same,
            "t1": decorate(r1, "Past %d | %s" % (y1, l1), leg), "t2": decorate(r2, "Present %d | %s" % (y2, l2), leg2)}

def analyse(sel, radius, a, b, scale=30):
    return analyse_cached(round(sel["lat"], 3), round(sel["lon"], 3), sel["name"], radius, tuple(a), tuple(b), scale)

def _style(ax, title):
    ax.set_title(title, loc="left", fontsize=11, color="#8a948f", fontweight="bold")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color("#8a948f")
    ax.tick_params(colors="#8a948f", labelsize=9)
    ax.yaxis.grid(True, color="#8a948f", alpha=0.25); ax.set_axisbelow(True)

def _fig(w=7, h=3.2):
    f, ax = plt.subplots(figsize=(w, h)); f.patch.set_alpha(0); ax.patch.set_alpha(0)
    return f, ax

def fig_year(d):
    years = list(range(2001, LAST + 1))
    cols = ["#c0392b" if d["b"][0] <= y <= d["b"][1] else "#e0a030" if d["a"][0] <= y <= d["a"][1] else "#6f9f86" for y in years]
    f, ax = _fig()
    ax.bar(years, [d["yearly"].get(y, 0.0) for y in years], color=cols)
    _style(ax, "Forest loss per year (ha): amber = past, red = recent")
    return f

def fig_month(d):
    mo = d["alerts"]["monthly"]
    f, ax = _fig()
    ax.bar(range(1, 13), [mo.get(i, 0.0) for i in range(1, 13)], color="#17a2b8")
    ax.set_xticks(range(1, 13))
    _style(ax, "Near-real-time alerts %d by month (ha)" % d["alerts"]["year"])
    return f

def fig_compare(d):
    sa, ra, sb, rb, chg = stats(d)
    f, ax = _fig(4.2, 3.2)
    bars = ax.bar(["Past\n%d-%d" % d["a"], "Recent\n%d-%d" % d["b"]], [ra, rb], color=["#e0a030", "#c0392b"], width=0.55)
    for bar, v in zip(bars, [ra, rb]):
        ax.text(bar.get_x() + bar.get_width() / 2, v, "%.0f" % v, ha="center", va="bottom", color="#8a948f", fontsize=10, fontweight="bold")
    _style(ax, "Average loss per year (ha)")
    return f

def fig_cum(d):
    years = list(range(2001, LAST + 1)); run = 0.0; cum = []
    for y in years:
        run += d["yearly"].get(y, 0.0); cum.append(run)
    f, ax = _fig()
    ax.plot(years, cum, color="#c0392b", lw=2.5); ax.fill_between(years, cum, color="#c0392b", alpha=0.18)
    _style(ax, "Cumulative forest loss since 2001 (ha)")
    return f

def fig_zones(d):
    zs = list(d["legal"]); f, ax = _fig(5, 3.2)
    nat = [d["legal"][z][0]["nat"] for z in zs]; non = [d["legal"][z][0]["non"] for z in zs]
    xs = range(len(zs))
    ax.bar([x - 0.2 for x in xs], nat, width=0.4, color="#c0392b", label="Natural forest")
    ax.bar([x + 0.2 for x in xs], non, width=0.4, color="#e0a030", label="Other tree cover")
    ax.set_xticks(list(xs)); ax.set_xticklabels(["Strict\nprotected", "Other\nprotected", "Outside\nprotected"])
    ax.legend(frameon=False, labelcolor="#8a948f", fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.22), ncol=2)
    _style(ax, "Recent-period loss by zone (ha)")
    return f

def fig_landcover(d):
    lc = {k: v for k, v in sorted(d["landcover"].items(), key=lambda kv: -kv[1]) if v >= 0.5}
    f, ax = _fig(5, 3.2)
    ks = list(lc)[::-1]
    ax.barh([WC_NAMES.get(k, str(k)) for k in ks], [lc[k] for k in ks], color=[WC_COLORS.get(k, "#888") for k in ks])
    for i, k in enumerate(ks):
        ax.text(lc[k], i, " %.0f%%" % lc[k], va="center", color="#8a948f", fontsize=9)
    _style(ax, "Land cover in the area today (% of area)")
    ax.yaxis.grid(False)
    return f

def findings(d):
    y = d["yearly"]; tot = sum(y.values()); tc0 = d.get("tc2000") or 0
    sa, ra, sb, rb, chg = stats(d); out = []
    if tc0 > 0:
        out.append("Since 2001 this area lost %s ha of tree cover, %.1f%% of the %s ha that stood in 2000 (canopy 30%% or more)." % (f"{tot:,.0f}", tot / tc0 * 100, f"{tc0:,.0f}"))
    if y:
        pk = max(y, key=y.get)
        out.append("The worst year was %d with %s ha lost. The latest year in the data (%d) lost %s ha." % (pk, f"{y[pk]:,.0f}", LAST, f"{y.get(LAST, 0.0):,.0f}"))
    if chg == chg:
        out.append("The loss rate went from %.0f ha/yr (%d-%d) to %.0f ha/yr (%d-%d), a change of %+.0f%% in the yearly loss RATE (not the share of forest lost)." % (ra, *d["a"], rb, *d["b"], chg))
    al = d["alerts"]
    if al["covered"]:
        out.append("Live alerts: %.0f ha so far in %d, of which %.0f ha in the last 90 days." % (al["total"], al["year"], al["last90"]))
    else:
        out.append("Live alerts are not available here because the place is outside 30N-30S.")
    natpa = sum(d["legal"][z][0]["nat"] for z in ("strict", "other"))
    out.append("Natural forest lost inside protected areas in the recent period (%d-%d): %.1f ha." % (*d["b"], natpa))
    lc = d.get("landcover") or {}
    if lc:
        out.append("Land cover today: %.0f%% tree cover, %.0f%% cropland, %.0f%% built-up." % (lc.get(10, 0), lc.get(40, 0), lc.get(50, 0)))
    return out

NEXT = {"illegal": ["Cross-check the flagged spots with the park or forest authority's records.",
                    "Open the Past vs present imagery section and look at the same spots in both years.",
                    "If the loss is confirmed and has no permit, report it to the forest department or park warden."],
        "verify": ["Ask the state forest department whether felling permits or land-diversion approvals exist for this site.",
                   "Check land-use and title records at the loss locations.",
                   "Use the imagery comparison to see whether the cleared land became farm, plantation or settlement."],
        "permitted": ["Confirm in the imagery comparison that it is plantation or crop harvesting.",
                      "Re-run later to watch for new alerts."],
        "none": ["No action needed. Re-run later to watch for new alerts."]}

def stats(d):
    (a0, a1), (b0, b1) = d["a"], d["b"]
    sa = sum(d["yearly"].get(y, 0.0) for y in range(a0, a1 + 1)); ra = sa / (a1 - a0 + 1)
    sb = sum(d["yearly"].get(y, 0.0) for y in range(b0, b1 + 1)); rb = sb / (b1 - b0 + 1)
    chg = (rb - ra) / ra * 100 if ra else float("nan")
    return sa, ra, sb, rb, chg

def banner(d):
    worst = max((v[1] for v in d["legal"].values()), key=lambda k: SEV[k])
    return {"illegal": (SEVCOL["illegal"], "LIKELY ILLEGAL activity found"),
            "verify": (SEVCOL["verify"], "NEEDS VERIFICATION: possible unauthorised loss, no permit data"),
            "permitted": (SEVCOL["permitted"], "LOWER CONCERN: loss looks like plantation/farmland (permits not checked)"),
            "none": (SEVCOL["none"], "No notable loss in this period")}[worst]

def b64(fig):
    buf = io.BytesIO(); fig.savefig(buf, format="png", dpi=130, bbox_inches="tight"); plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()

VERDICT_TXT = {"illegal": "Likely illegal", "verify": "Needs verification", "permitted": "Lower concern", "none": "No notable loss"}

def worst_of(d):
    return max((v[1] for v in d["legal"].values()), key=lambda k: SEV[k])

def report_id(d):
    h = hashlib.md5(("%s|%.3f|%.3f" % (d["addr"], d["lat"], d["lon"])).encode()).hexdigest()[:6].upper()
    return "FW-%s-%s" % (datetime.datetime.now().strftime("%Y%m%d-%H%M"), h)

def default_meta():
    return {"title": "AI-Based Deforestation Detection and Legality Check",
            "course": "B.Tech CSE, Major Project (B22CI0702), REVA University",
            "guide": "Ms Nandini S", "team": "Nikhil Sollapure, (add team members)"}

def png(fig):
    fig.patch.set_facecolor("white"); fig.patch.set_alpha(1)
    for ax in fig.axes:
        ax.patch.set_facecolor("white"); ax.patch.set_alpha(1)
    buf = io.BytesIO(); fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", facecolor="white"); plt.close(fig)
    return buf.getvalue()

def report_charts(d):
    out = [("Forest loss per year", png(fig_year(d))), ("Past vs recent loss rate", png(fig_compare(d))),
           ("Cumulative loss", png(fig_cum(d))), ("Loss by zone", png(fig_zones(d)))]
    if d.get("landcover"):
        out.append(("Land cover today", png(fig_landcover(d))))
    if d["alerts"]["covered"]:
        out.append(("Live alerts by month", png(fig_month(d))))
    return out

def summary_rows(d, meta=None):
    sa, ra, sb, rb, chg = stats(d); al = d["alerts"]; tot = sum(d["yearly"].values()); tc0 = d.get("tc2000") or 0
    rows = [("Place", d["addr"]), ("Latitude, longitude", "%.4f, %.4f" % (d["lat"], d["lon"])), ("Radius (km)", d["radius"]),
            ("Past period", "%d-%d" % tuple(d["a"])), ("Recent period", "%d-%d" % tuple(d["b"])),
            ("Overall verdict", VERDICT_TXT[worst_of(d)]),
            ("Past loss rate (ha/yr)", round(ra, 1)), ("Recent loss rate (ha/yr)", round(rb, 1)),
            ("Change in loss rate (%)", round(chg, 1) if chg == chg else "n/a"),
            ("Tree cover lost since 2001 (ha)", round(tot, 1)), ("Tree cover in 2000 (ha)", round(tc0, 1)),
            ("Share of 2000 forest lost (%)", round(tot / tc0 * 100, 1) if tc0 else "n/a"),
            ("Alerts this year (ha)", round(al["total"], 1) if al["covered"] else "n/a (outside 30N-30S)"),
            ("Alerts last 90 days (ha)", round(al["last90"], 1) if al["covered"] else "n/a"),
            ("Generated", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")), ("Hansen data last year", LAST)]
    if meta:
        rows = [("Project", meta["title"]), ("Course", meta["course"]), ("Guide", meta["guide"]), ("Team", meta["team"])] + rows
    return rows

def history_row(d):
    sa, ra, sb, rb, chg = stats(d); tot = sum(d["yearly"].values()); tc0 = d.get("tc2000") or 0; al = d["alerts"]
    return {"Place": d["addr"], "Radius km": d["radius"], "Past period": "%d-%d" % tuple(d["a"]),
            "Recent period": "%d-%d" % tuple(d["b"]), "Past ha/yr": round(ra, 1), "Recent ha/yr": round(rb, 1),
            "Change %": round(chg, 1) if chg == chg else None, "Lost since 2001 (ha)": round(tot, 1),
            "% of 2000 forest": round(tot / tc0 * 100, 1) if tc0 else None,
            "Alerts last 90 d (ha)": round(al["last90"], 1) if al["covered"] else None,
            "Verdict": VERDICT_TXT[worst_of(d)], "Added": datetime.datetime.now().strftime("%H:%M")}

def tables(d):
    legal = pd.DataFrame([{"Zone": LABELS[z], "Natural forest loss (ha)": round(r["nat"], 1), "Other loss (ha)": round(r["non"], 1),
                           "Now farm/town (ha)": round(r["farm"], 1), "Alerts this year (ha)": round(r["alert"], 1),
                           "Fire-linked loss (ha)": round(r["fire"], 1), "Verdict": VERDICT_TXT[sv], "Evidence": t}
                          for z, (r, sv, t) in d["legal"].items()])
    yearly = pd.DataFrame({"Year": list(d["yearly"]), "Forest lost (ha)": [round(v, 2) for v in d["yearly"].values()]})
    lc = pd.DataFrame([{"Land cover": WC_NAMES.get(k, str(k)), "Share of area (%)": round(v, 1)}
                       for k, v in sorted(d.get("landcover", {}).items(), key=lambda kv: -kv[1])])
    pa = pd.DataFrame(d.get("protected", []))
    mo = pd.DataFrame({"Month": list(d["alerts"]["monthly"]), "Alerts (ha)": [round(v, 2) for v in d["alerts"]["monthly"].values()]})
    return legal, yearly, lc, pa, mo

def make_csv(d):
    legal, yearly, lc, pa, mo = tables(d)
    yearly.insert(0, "Place", d["addr"])
    return yearly.to_csv(index=False).encode("utf-8")

def make_excel(d, meta, history):
    legal, yearly, lc, pa, mo = tables(d)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        pd.DataFrame(summary_rows(d, meta), columns=["Item", "Value"]).to_excel(xw, sheet_name="Summary", index=False)
        yearly.to_excel(xw, sheet_name="Loss per year", index=False)
        legal.to_excel(xw, sheet_name="Legal by zone", index=False)
        for nm, df in (("Land cover", lc), ("Protected areas", pa), ("Alerts by month", mo), ("Session comparison", pd.DataFrame(history))):
            if len(df):
                df.to_excel(xw, sheet_name=nm, index=False)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                w = max(len(str(c.value)) if c.value is not None else 0 for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(60, max(10, w + 2))
    return buf.getvalue()

def make_pdf(d, meta, imagery=None):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image as RLImage, KeepTogether
    rid = report_id(d); W = A4[0] - 30 * mm
    L = lambda t: _html.escape(str(t).encode("cp1252", "replace").decode("cp1252"))
    ss = getSampleStyleSheet()
    H1 = ParagraphStyle("H1", parent=ss["Heading1"], fontSize=17, leading=21, textColor=colors.white)
    H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontSize=12.5, textColor=colors.HexColor("#0b3d2e"), spaceBefore=10, spaceAfter=4)
    B = ParagraphStyle("B", parent=ss["BodyText"], fontSize=9.5, leading=13)
    SM = ParagraphStyle("SM", parent=B, fontSize=8, leading=10.5, textColor=colors.HexColor("#444444"))
    WH = ParagraphStyle("WH", parent=B, textColor=colors.white, fontSize=9.5)
    TB = ParagraphStyle("TB", parent=B, fontSize=8, leading=10)
    BUL = ParagraphStyle("BUL", parent=B, leftIndent=12, bulletIndent=2)
    P = lambda t, st=B: Paragraph(L(t).replace("&lt;b&gt;", "<b>").replace("&lt;/b&gt;", "</b>"), st)
    def img(data, width):
        from PIL import Image as PI
        w, h = PI.open(io.BytesIO(data)).size
        return RLImage(io.BytesIO(data), width=width, height=width * h / w)
    story = []
    ht = Table([[P(meta["title"], H1)], [P(meta["course"] + "  |  Guide: " + meta["guide"], WH)], [P("Team: " + meta["team"], WH)]], colWidths=[W])
    ht.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#0b3d2e")), ("LEFTPADDING", (0, 0), (-1, -1), 10),
                            ("TOPPADDING", (0, 0), (-1, 0), 10), ("BOTTOMPADDING", (0, -1), (-1, -1), 10)]))
    story += [ht, Spacer(1, 8)]
    sa, ra, sb, rb, chg = stats(d); al = d["alerts"]; tot = sum(d["yearly"].values()); tc0 = d.get("tc2000") or 0
    meta_rows = [[P("<b>Place</b>", B), P(d["addr"])], [P("<b>Coordinates</b>", B), P("%.4f, %.4f  (radius %d km)" % (d["lat"], d["lon"], d["radius"]))],
                 [P("<b>Periods</b>", B), P("Past %d-%d, recent %d-%d" % (*d["a"], *d["b"]))],
                 [P("<b>Report ID</b>", B), P(rid + "  |  generated " + datetime.datetime.now().strftime("%d %b %Y, %H:%M"))]]
    mt = Table(meta_rows, colWidths=[34 * mm, W - 34 * mm]); mt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cccccc")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [mt, Spacer(1, 8)]
    col, txt = banner(d)
    bt = Table([[P("<b>%s</b>" % txt, ParagraphStyle("V", parent=B, textColor=colors.white, fontSize=12))]], colWidths=[W])
    bt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(col)), ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8), ("LEFTPADDING", (0, 0), (-1, -1), 10)]))
    story += [bt, Spacer(1, 8)]
    KS = ParagraphStyle("KS", parent=B, fontSize=14, leading=17, textColor=colors.HexColor("#0b3d2e"))
    cells = [[P("<b>%.0f ha/yr</b>" % ra, KS), P("<b>%.0f ha/yr</b>" % rb, KS), P("<b>%s ha</b>" % f"{tot:,.0f}", KS),
              P("<b>%s</b>" % ("%.0f ha" % al["last90"] if al["covered"] else "n/a"), KS)],
             [P("Past loss rate", SM), P("Recent loss rate (%s)" % ("%+.0f%%" % chg if chg == chg else "n/a"), SM),
              P("Lost since 2001 (%s of 2000 forest)" % ("%.1f%%" % (tot / tc0 * 100) if tc0 else "n/a"), SM), P("Alerts, last 90 days", SM)]]
    kt = Table(cells, colWidths=[W / 4] * 4); kt.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#2a9d6a")), ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cccccc")),
                                                                  ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eef7f1"))]))
    story += [kt, P("Key findings", H2)]
    story += [Paragraph(L(x), BUL, bulletText="•") for x in findings(d)]
    if d.get("map_png"):
        story.append(KeepTogether([P("Overview map (recent-period loss and protected areas)", H2), img(d["map_png"], W * 0.6), Spacer(1, 4)]))
    charts = report_charts(d)
    story.append(P("Charts", H2))
    rows = []
    for i in range(0, len(charts), 2):
        pair = charts[i:i + 2]
        rows.append([img(c[1], W / 2 - 4) for c in pair] + ([""] if len(pair) == 1 else []))
    ct = Table(rows, colWidths=[W / 2, W / 2]); ct.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(ct)
    story.append(P("Legality evidence by zone (recent period, hectares)", H2))
    head = [P("<b>%s</b>" % h, TB) for h in ["Zone", "Natural forest loss", "Other loss", "Now farm/town", "Alerts this year", "Fire-linked", "Verdict"]]
    lrows = [head]
    for z, (r, sv, t) in d["legal"].items():
        lrows.append([P(LABELS[z], TB), P("%.1f" % r["nat"], TB), P("%.1f" % r["non"], TB), P("%.1f" % r["farm"], TB), P("%.1f" % r["alert"], TB),
                      P("%.1f" % r["fire"], TB), Paragraph("<font color='%s'><b>%s</b></font><br/>%s" % (SEVCOL[sv], L(VERDICT_TXT[sv]), L(t)), TB)])
    lt = Table(lrows, colWidths=[24 * mm, 17 * mm, 15 * mm, 17 * mm, 17 * mm, 19 * mm, W - 109 * mm], repeatRows=1)
    lt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#bbbbbb")), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8efe9")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(lt)
    story.append(P("Protected areas in this region", H2))
    if d.get("protected"):
        prow = [[P("<b>Name</b>", TB), P("<b>Type</b>", TB), P("<b>IUCN</b>", TB), P("<b>Since</b>", TB)]]
        for p in d["protected"][:15]:
            prow.append([P(p.get("Name") or "", TB), P(p.get("Type") or "", TB), P(p.get("IUCN category") or "", TB), P(p.get("Since") or "", TB)])
        pt = Table(prow, colWidths=[W * 0.42, W * 0.32, W * 0.13, W * 0.13], repeatRows=1)
        pt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#bbbbbb")), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8efe9"))]))
        story.append(pt)
    else:
        story.append(P("No protected area (WDPA) overlaps this region."))
    story.append(P("What to check next", H2))
    story += [Paragraph(L(x), BUL, bulletText="•") for x in NEXT[worst_of(d)]]
    if imagery and not imagery.get("error") and imagery.get("t1") and imagery.get("t2"):
        story.append(KeepTogether([P("Past vs present satellite pictures", H2),
                                   Table([[img(imagery["t1"], W / 2 - 4), img(imagery["t2"], W / 2 - 4)]], colWidths=[W / 2, W / 2]),
                                   P("Pictures are satellite composites. Colour differences between years can come from the satellite, season and haze, so rely on the highlighted loss patches and the loss figures.", SM)]))
    story.append(P("Method, sources and limits", H2))
    story.append(P("Sources: Hansen Global Forest Change (tree-cover loss), GLAD-L alerts (live alerts, 30N-30S), Nature Trace natural forest map (2020), WDPA protected areas, ESA WorldCover 2021, NASA FIRMS fire hotspots, Landsat and Sentinel-2 imagery.", SM))
    story.append(P("Method: loss is counted on pixels with 30% or more tree cover in 2000, then overlaid on protected-area boundaries, natural-forest and fire layers. The verdict is rule-based: loss inside strictly protected areas is flagged likely illegal unless mostly fire-linked; loss in other protected areas, or natural forest lost outside them, needs verification; loss that is mostly not natural forest is lower concern.", SM))
    story.append(P("Limits: the verdict cannot see permits, land titles or court orders, so it shows where to look and is not a legal finding. Loss includes plantation harvest. Live alerts arrive days to a week late and cover only 30N-30S. The natural-forest map is for 2020. A random-forest model was tried and did not generalise, so it is not used.", SM))
    def foot(canvas, doc_):
        canvas.saveState(); canvas.setFont("Helvetica", 7.5); canvas.setFillColor(colors.HexColor("#666666"))
        canvas.drawString(15 * mm, 9 * mm, "Forest Watch | %s | %s" % (rid, d["addr"][:70].encode("cp1252", "replace").decode("cp1252")))
        canvas.drawRightString(A4[0] - 15 * mm, 9 * mm, "Page %d" % doc_.page); canvas.restoreState()
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=16 * mm,
                      title="Forest Watch report: " + d["addr"], author=meta["team"]).build(story, onFirstPage=foot, onLaterPages=foot)
    return buf.getvalue()

def report_html(d, meta=None, imagery=None):
    meta = meta or default_meta()
    sa, ra, sb, rb, chg = stats(d); col, txt = banner(d); al = d["alerts"]; rid = report_id(d)
    e = _html.escape
    rows = "".join("<tr><td>%s</td><td>%.1f</td><td>%.1f</td><td>%.1f</td><td>%.1f</td><td>%.1f</td><td><b style='color:%s'>%s</b><br>%s</td></tr>"
                   % (LABELS[z], r["nat"], r["non"], r["farm"], r["alert"], r["fire"], SEVCOL[sv], VERDICT_TXT[sv], e(t)) for z, (r, sv, t) in d["legal"].items())
    fl = "".join("<li>%s</li>" % e(x) for x in findings(d))
    ns = "".join("<li>%s</li>" % e(x) for x in NEXT[worst_of(d)])
    pr = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (e(str(p["Name"])), e(str(p["Type"])), e(str(p["IUCN category"])), e(str(p["Since"])))
                 for p in d.get("protected", [])) or "<tr><td colspan=4>None found in this area</td></tr>"
    near = ("%.1f ha alerts in %d, %.1f ha in the last 90 days" % (al["total"], al["year"], al["last90"]) if al["covered"] else "no GLAD-L coverage here (outside 30N-30S)")
    imgtag = lambda data, w="100%": '<img src="data:image/png;base64,%s" style="width:%s">' % (base64.b64encode(data).decode(), w)
    mapimg = ("<h2>Overview map</h2>" + imgtag(d["map_png"], "75%")) if d.get("map_png") else ""
    charts = "".join('<div style="display:inline-block;width:49%%;vertical-align:top">%s</div>' % imgtag(c[1]) for c in report_charts(d))
    imgsec = ""
    if imagery and not imagery.get("error") and imagery.get("t1") and imagery.get("t2"):
        imgsec = ("<h2>Past vs present satellite pictures</h2><div style='display:flex;gap:8px'>%s%s</div>"
                  "<small>Colour differences between years can come from the satellite, season and haze. Rely on the highlighted loss patches and the loss figures.</small>"
                  % (imgtag(imagery["t1"], "50%"), imgtag(imagery["t2"], "50%")))
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Forest Watch report</title>
<style>body{{font-family:Arial,sans-serif;max-width:980px;margin:24px auto;padding:0 16px;color:#222}}
table{{border-collapse:collapse;width:100%;font-size:13px}}td,th{{border:1px solid #ccc;padding:6px;text-align:left;vertical-align:top}}
th{{background:#e8efe9}}.b{{padding:12px 16px;border-radius:6px;color:#fff;font-weight:bold;font-size:18px}}
.h{{background:#0b3d2e;color:#fff;padding:16px 20px;border-radius:8px}}.h h1{{margin:0 0 6px;font-size:22px}}
small{{color:#555}}h2{{color:#0b3d2e;margin-top:22px}}</style></head><body>
<div class="h"><h1>{e(meta['title'])}</h1>{e(meta['course'])}<br>Guide: {e(meta['guide'])} | Team: {e(meta['team'])}</div>
<p><b>Place:</b> {e(d['addr'])}<br><b>Coordinates:</b> {d['lat']:.4f}, {d['lon']:.4f} &nbsp; <b>Radius:</b> {d['radius']} km<br>
<b>Report ID:</b> {rid} &nbsp; <b>Generated:</b> {datetime.datetime.now().strftime('%d %b %Y, %H:%M')}</p>
<div class="b" style="background:{col}">{txt}</div>{mapimg}<h2>Past vs now</h2>
<p>Past period {d['a'][0]}-{d['a'][1]}: {sa:,.0f} ha, {ra:,.1f} ha/year.<br>Recent period {d['b'][0]}-{d['b'][1]}: {sb:,.0f} ha, {rb:,.1f} ha/year.<br>
Change in yearly loss rate: <b>{chg:+.0f}%</b>.<br>Near-real-time: {near}</p>
<h2>Key findings</h2><ul>{fl}</ul><h2>Charts</h2>{charts}
<h2>Legality evidence by zone (recent period, ha)</h2><table><tr><th>Zone</th><th>Natural forest loss</th><th>Other loss</th><th>Now farm/town</th><th>Alerts this year</th><th>Fire-linked</th><th>Verdict</th></tr>{rows}</table>
<h2>Protected areas in this region</h2><table><tr><th>Name</th><th>Type</th><th>IUCN</th><th>Since</th></tr>{pr}</table>
<h2>What to check next</h2><ul>{ns}</ul>{imgsec}
<h2>Sources</h2><small>Hansen Global Forest Change, GLAD-L alerts, Nature Trace natural forest (2020), WDPA, ESA WorldCover 2021, NASA FIRMS, Landsat and Sentinel-2.</small>
<h2>Limits</h2><small>Rule-based verdicts from public data. They cannot see permits, land titles or court orders, so they show where to look, not a legal finding. Loss includes plantation harvest. Live alerts arrive days to a week late and cover only 30N-30S. The natural-forest map is for 2020.</small></body></html>"""

def choose(lat, lon, name, view=None):
    st.session_state["sel"] = {"lat": lat, "lon": lon, "name": name}
    if view:
        st.session_state["center"] = [lat, lon]; st.session_state["zoom"] = 7
    st.session_state["go"] = True
    st.session_state["show_picker"] = False
    st.rerun(scope="app")

def parse_latlon(txt):
    try:
        la, lo = [float(x) for x in txt.replace(";", ",").split(",")[:2]]
        if -90 <= la <= 90 and -180 <= lo <= 180:
            return la, lo
    except Exception:
        pass
    return None

@st.fragment
def picker():
    left, right = st.columns([1, 2.3])
    with right:
        pm = folium.Map(location=st.session_state.get("center", [10.0, 20.0]),
                        zoom_start=st.session_state.get("zoom", 2), tiles=None, control_scale=True,
                        doubleClickZoom=False)
        folium.TileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", attr="Esri", name="Satellite").add_to(pm)
        folium.TileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}", attr="Esri", name="Labels").add_to(pm)
        for n, (la, lo) in HOTSPOTS.items():
            folium.CircleMarker([la, lo], radius=5, color="#2ecc71", fill=True, fill_opacity=0.9, tooltip=n).add_to(pm)
        res = st_folium(pm, height=430, use_container_width=True, key="picker", returned_objects=["last_clicked"])
        st.caption("Click once on the map to mark a place, then press the green button on the left. Scroll or use + / - to zoom.")
    lc = res.get("last_clicked") if res else None
    if lc:
        k = (round(lc["lat"], 4), round(lc["lng"], 4))
        if k != st.session_state.get("last_click"):
            st.session_state["last_click"] = k
            st.session_state["pending"] = {"lat": lc["lat"], "lon": lc["lng"],
                                           "name": reverse_name(round(lc["lat"], 3), round(lc["lng"], 3))}
    with left:
        hot = st.selectbox("Famous hotspots", ["Select a place..."] + list(HOTSPOTS), key="hot")
        q = st.text_input("Search any place", key="q", placeholder="e.g. Kodagu, Karnataka, India")
        ll = st.text_input("Or type latitude, longitude", key="ll", placeholder="11.685, 76.132")
        pend = st.session_state.get("pending")
        if pend:
            st.success("Marked on map: " + pend["name"])
            if st.button("🌳 Analyse this place", type="primary", use_container_width=True, key="go_pending"):
                choose(pend["lat"], pend["lon"], pend["name"])
        sel_now = st.session_state.get("sel")
        if sel_now:
            st.info("Last analysed: " + sel_now["name"])
    if hot != "Select a place..." and hot != st.session_state.get("last_hot"):
        st.session_state["last_hot"] = hot
        la, lo = HOTSPOTS[hot]
        choose(la, lo, hot, view=True)
    if q.strip() and q != st.session_state.get("last_q"):
        st.session_state["last_q"] = q
        try:
            la, lo, addr = geocode(q.strip())
            parts = addr.split(", ")
            choose(la, lo, addr if len(parts) <= 4 else ", ".join([parts[0]] + parts[-3:]), view=True)
        except ValueError:
            st.warning("Place not found. Try adding the state and country, or click the map.")
    if ll.strip() and ll != st.session_state.get("last_ll"):
        st.session_state["last_ll"] = ll
        p = parse_latlon(ll)
        if p:
            choose(p[0], p[1], reverse_name(round(p[0], 3), round(p[1], 3)), view=True)
        else:
            st.warning("Type it like this: 11.685, 76.132")

sel = st.session_state.get("sel")
with st.sidebar:
    st.markdown("### 🌳 Forest Watch")
    if sel:
        st.markdown("**📍 " + _html.escape(sel["name"]) + "**")
        st.caption("%.3f, %.3f" % (sel["lat"], sel["lon"]))
    else:
        st.caption("No place selected yet.")
    radius = st.slider("Radius around the point (km)", 5, 40, 20, key="radius")
    yrs = list(range(2001, LAST + 1))
    pa = st.select_slider("Past period (A)", options=yrs, value=(2011, 2015))
    pb = st.select_slider("Recent period (B)", options=yrs, value=(LAST - 4, LAST))
    detail = st.radio("Detail", ["Detailed (30 m)", "Quick preview (60 m, faster)"], index=0)
    run_btn = st.button("Run analysis again", type="primary", disabled=sel is None, use_container_width=True)
auto = st.session_state.pop("go", False)

st.markdown("""<div class="hero"><div class="t">Forest Watch</div>
<div class="s">Pick any place on Earth. See live forest-loss alerts, compare it with past years, and check whether the loss looks legal.</div>
<span class="chip">🛰️ Near-real-time alerts</span><span class="chip">📈 Past vs now</span><span class="chip">⚖️ Legal or illegal check</span><span class="chip">🌍 Worldwide</span></div>""",
            unsafe_allow_html=True)

if sel and (run_btn or auto):
    try:
        with st.spinner("Analysing %s. This takes 1-2 minutes..." % sel["name"]):
            st.session_state["data"] = analyse(sel, radius, pa, pb, 30 if detail.startswith("Detailed") else 60)
    except Exception as e:
        st.error("Analysis failed: " + str(e)[:300])
data = st.session_state.get("data")
if data is not None:
    _sig = (data["addr"], data["radius"], tuple(data["a"]), tuple(data["b"]))
    if _sig not in st.session_state.setdefault("hist_sigs", set()):
        st.session_state["hist_sigs"].add(_sig)
        st.session_state.setdefault("history", []).append(history_row(data))

if data is not None and not st.session_state.get("show_picker"):
    st.button("📍 Change place", on_click=lambda: st.session_state.update(show_picker=True))
if data is None or st.session_state.get("show_picker"):
    picker()
if data is None:
    st.info("Click the map, pick a hotspot or search a place. Verdicts are rule-based from public data and cannot see permits.")
    st.stop()

col, txt = banner(data)
st.markdown("<div class='place'>📍 %s</div>" % _html.escape(data["addr"]), unsafe_allow_html=True)
st.markdown("<div class='vbanner' style='background:%s'>%s</div>" % (col, txt), unsafe_allow_html=True)
st.caption("Radius %d km | Past period %d-%d | Recent period %d-%d" % (data["radius"], *data["a"], *data["b"]))

sa, ra, sb, rb, chg = stats(data)
al = data["alerts"]
tot = sum(data["yearly"].values()); tc0 = data.get("tc2000") or 0
c1, c2, c3, c4 = st.columns(4)
c1.metric("Past loss rate (A)", "%.0f ha/yr" % ra)
c2.metric("Recent loss rate (B)", "%.0f ha/yr" % rb, "%+.0f%% vs past rate" % chg if chg == chg else None, delta_color="inverse")
if al["covered"]:
    c3.metric("Live alerts %d (last 90 days)" % al["year"], "%.0f ha" % al["last90"], "%.0f ha this year" % al["total"], delta_color="off")
else:
    c3.metric("Live alerts", "n/a", "outside 30N-30S", delta_color="off")
c4.metric("Lost since 2001", "%s ha" % f"{tot:,.0f}", "%.1f%% of the forest that stood in 2000" % (tot / tc0 * 100) if tc0 else None, delta_color="off")

VIEWS = ["🗺️ Map", "📋 Summary", "🛰️ Past vs present imagery", "📈 Charts", "⚖️ Legal verdict", "📄 Report & downloads", "ℹ️ About"]
view = st.radio("Section", VIEWS, horizontal=True, label_visibility="collapsed", key="view")

if view == VIEWS[0]:
    L = data["layers"]
    m = folium.Map(location=[data["lat"], data["lon"]], zoom_start=11, tiles=None)
    folium.TileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                     attr="Esri", name="Satellite").add_to(m)
    folium.TileLayer(L["loss"], attr="Hansen", name="Forest loss by year (yellow old to purple new)", show=False).add_to(m)
    folium.TileLayer(L["non_loss"], attr="Hansen", name="Recent loss, not natural forest (orange)").add_to(m)
    folium.TileLayer(L["nat_loss"], attr="Hansen", name="Recent loss, natural forest (red)").add_to(m)
    folium.TileLayer(L["pa"], attr="WDPA", name="Protected areas (blue lines)").add_to(m)
    folium.TileLayer(L["strict"], attr="WDPA", name="Strictly protected (white lines)").add_to(m)
    if L.get("alerts"):
        folium.TileLayer(L["alerts"], attr="GLAD-L", name="Live alerts this year (cyan)").add_to(m)
    folium.Circle([data["lat"], data["lon"]], radius=data["radius"] * 1000, color="yellow", fill=False).add_to(m)
    dd = data["radius"] / 111.0
    m.fit_bounds([[data["lat"] - dd, data["lon"] - dd], [data["lat"] + dd, data["lon"] + dd]])
    folium.LayerControl().add_to(m)
    sw = lambda c: "<span style='display:inline-block;width:14px;height:14px;background:%s;border:1px solid #555;vertical-align:middle;margin-right:6px'></span>" % c
    ln = lambda c: "<span style='display:inline-block;width:14px;height:0;border-top:3px solid %s;vertical-align:middle;margin-right:6px'></span>" % c
    legend = ("<div style='position:fixed;bottom:24px;left:12px;z-index:9999;background:rgba(255,255,255,.94);padding:9px 12px;"
              "border-radius:8px;font:12px/1.55 Arial;color:#222;box-shadow:0 1px 6px rgba(0,0,0,.45)'><b>Map legend</b><br>"
              + sw("#ff0000") + "Natural forest lost (%d-%d)<br>" % tuple(data["b"])
              + sw("#ffa500") + "Other tree cover lost (%d-%d)<br>" % tuple(data["b"])
              + sw("#00ffff") + "New alerts this year<br>"
              + ln("#3399ff") + "Protected area<br>" + ln("#ffffff") + "Strictly protected area<br>"
              + ln("#ffff00") + "Analysed radius</div>")
    m.get_root().html.add_child(folium.Element(legend))
    st_folium(m, height=580, use_container_width=True, returned_objects=[], key="result_map")
    with st.expander("What do the colours mean?"):
        st.markdown("""
| Colour | Meaning |
|---|---|
| 🟥 **Red** | Natural forest lost in the recent period. The most serious kind of loss. |
| 🟧 **Orange** | Tree cover lost in the recent period that was **not** natural forest (plantation, orchard, regrowth or farmland). |
| 🟦 **Cyan** | New forest-loss alerts this year (live, GLAD-L). Alerts arrive days to a week late. |
| 🔵 **Blue lines** | Protected areas such as reserves and parks (WDPA). |
| ⬜ **White lines** | Strictly protected areas (national parks, sanctuaries, IUCN categories Ia, Ib, II). |
| 🟡 **Yellow circle** | The area that was analysed. |
| 🟨🟧🟥🟪 **Forest loss by year** (layer is off, switch it on in the layer box) | Yellow = 2001 (oldest), orange and red = middle years, purple = latest year. |

Use the layer box at the top right of the map to turn layers on and off.
""")

elif view == VIEWS[1]:
    if data.get("map_png"):
        st.image(data["map_png"], use_container_width=True)
    st.subheader("Key findings")
    for x in findings(data):
        st.markdown("- " + x)
    worst = max((v[1] for v in data["legal"].values()), key=lambda k: SEV[k])
    st.subheader("What to check next")
    for x in NEXT[worst]:
        st.markdown("- " + x)
    g1, g2 = st.columns(2)
    if data.get("landcover"):
        g1.pyplot(fig_landcover(data))
    g2.pyplot(fig_zones(data))
    top = sorted(data["yearly"].items(), key=lambda kv: -kv[1])[:5]
    st.subheader("Five worst years")
    st.dataframe(pd.DataFrame([{"Year": y, "Forest lost (ha)": round(v, 1)} for y, v in top]), use_container_width=True, hide_index=True)
    st.subheader("Protected areas in this region")
    if data.get("protected"):
        st.dataframe(pd.DataFrame(data["protected"]), use_container_width=True, hide_index=True)
    else:
        st.caption("No protected area (WDPA) overlaps this region.")

elif view == VIEWS[2]:
    ys = list(range(2000, datetime.date.today().year + 1))
    cA, cB, cC = st.columns([1, 1, 1])
    d1 = min(max(data["a"][0], 2000), ys[-1]); d2 = min(data["b"][1], ys[-1])
    y1 = cA.selectbox("Past year", ys, index=ys.index(d1), key="y1")
    y2 = cB.selectbox("Present year", ys, index=ys.index(d2), key="y2")
    mode = st.radio("Picture style", [MODE_NAT, MODE_VEG], horizontal=True, key="img_mode")
    like = st.checkbox("Use the same satellite family for both years (fairer comparison, Landsat 30 m). Untick for a sharper Sentinel-2 picture of recent years.",
                       value=True, key="img_like")
    MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    mo = st.select_slider("Months of the year to use (the same months for both years)", options=list(range(1, 13)),
                          value=(1, 12), format_func=lambda m: MON[m - 1], key="img_months")
    st.caption("Tip: using only the clear, dry months (for example Dec to Mar in Kerala and Karnataka, Jun to Sep in much of Brazil) gives cleaner and fairer pictures and loads faster.")
    hl = st.checkbox("Highlight in red (magenta in vegetation view) the forest lost between the two years, from Hansen data. This is the reliable change signal.",
                     value=True, key="img_hl")
    cC.markdown("<div style='height:1.9rem'></div>", unsafe_allow_html=True)
    key = (round(data["lat"], 3), round(data["lon"], 3), data["radius"], y1, y2, mode, like, hl, mo[0], mo[1])
    if cC.button("Load imagery", type="primary", use_container_width=True):
        st.session_state["img_req"] = key
    if y1 >= y2:
        st.warning("Choose a past year that is earlier than the present year.")
    elif st.session_state.get("img_req") == key:
        with st.spinner("Building the satellite pictures. This takes about a minute the first time..."):
            im = imagery_cached(*key)
        if "error" in im:
            st.error(im["error"] + " Try a neighbouring year.")
        else:
            st.session_state["last_img"] = {"key": key, "im": im}
            st.caption("Drag the slider on the map: left side shows %d, right side shows %d." % (y1, y2))
            ms = folium.Map(location=[data["lat"], data["lon"]], zoom_start=11, tiles=None)
            folium.TileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", attr="Esri", name="Base").add_to(ms)
            lt = folium.TileLayer(im["u1"], attr="Satellite", name=str(y1), overlay=True).add_to(ms)
            rt = folium.TileLayer(im["u2"], attr="Satellite", name=str(y2), overlay=True).add_to(ms)
            folium.plugins.SideBySideLayers(layer_left=lt, layer_right=rt).add_to(ms)
            dd = data["radius"] / 111.0
            ms.fit_bounds([[data["lat"] - dd, data["lon"] - dd], [data["lat"] + dd, data["lon"] + dd]])
            lab = lambda txt, pos: ("<div style='position:fixed;top:12px;%s:60px;z-index:9999;background:rgba(0,0,0,.65);color:#fff;"
                                    "padding:4px 12px;border-radius:6px;font:700 14px Arial'>%s</div>" % (pos, txt))
            ms.get_root().html.add_child(folium.Element(lab("Past: %d" % y1, "left") + lab("Present: %d" % y2, "right")))
            if mode == MODE_NAT and hl:
                ms.get_root().html.add_child(folium.Element(
                    "<div style='position:fixed;bottom:24px;left:12px;z-index:9999;background:rgba(255,255,255,.94);padding:8px 12px;border-radius:8px;"
                    "font:12px/1.55 Arial;color:#222;box-shadow:0 1px 6px rgba(0,0,0,.45)'><span style='display:inline-block;width:14px;height:14px;background:#ff0000;"
                    "vertical-align:middle;margin-right:6px'></span>Forest lost %d-%d (right side)</div>" % (y1 + 1, y2)))
            if mode == MODE_VEG:
                ms.get_root().html.add_child(folium.Element(
                    "<div style='position:fixed;bottom:24px;left:12px;z-index:9999;background:rgba(255,255,255,.94);padding:8px 12px;border-radius:8px;"
                    "font:12px/1.55 Arial;color:#222;box-shadow:0 1px 6px rgba(0,0,0,.45)'><b>Vegetation view</b><br>"
                    + "".join("<span style='display:inline-block;width:14px;height:14px;background:%s;border:1px solid #555;vertical-align:middle;margin-right:6px'></span>%s<br>" % (c, t) for c, t in (VEG_LEGEND + ([("#ff00ff", "Lost %d-%d (Hansen, right side)" % (y1 + 1, y2))] if hl else [])))
                    + "</div>"))
            st_folium(ms, height=560, use_container_width=True, returned_objects=[], key="swipe_map")
            i1, i2 = st.columns(2)
            for col_, tkey, yy_, ll_ in ((i1, "t1", y1, im["l1"]), (i2, "t2", y2, im["l2"])):
                if im[tkey]:
                    col_.image(im[tkey], use_container_width=True)
                else:
                    col_.warning("The picture for %d could not be built (Earth Engine timed out). Use the slider map above, or try a neighbouring year." % yy_)
            lost = sum(v for y, v in data["yearly"].items() if y1 < y <= y2)
            st.metric("Tree cover lost between %d and %d in this area" % (y1, y2), "%s ha" % f"{lost:,.0f}")
            if mode == MODE_NAT:
                st.caption("Natural colour. Dark green is dense forest, light brown and pale areas are cleared land or bare ground, grey-white patches are towns.")
            else:
                st.markdown("**Colour key (vegetation view):** " + " ".join(
                    "<span style='display:inline-block;width:14px;height:14px;background:%s;border:1px solid #888;vertical-align:middle;margin:0 4px 0 10px'></span>%s" % (c, t) for c, t in VEG_LEGEND),
                    unsafe_allow_html=True)
                st.caption("Greenness (NDVI) of each pixel. **Red = cleared or bare land**, yellow = sparse vegetation, light green = farmland or regrowth, dark green = dense forest, blue = water. "
                           "Cities and roads also show red. The same colour scale is used for both years, so a patch that turns from green to red was cleared.")
            st.caption(("The vegetation colours use one fixed scale for both years. " if im["same"] else
                        "Each picture is brightened on its own to remove haze, so compare shapes and patches, not exact colours. ")
                       + "Important: an older picture often looks less green than a new one because of a different satellite, season, haze and processing, not because forest grew back. Only the red or magenta patches (Hansen) and the loss figures show real forest loss. "
                       + "Years before 2013 use a 3-year composite to remove cloud and Landsat 7 stripes. Very cloudy regions can still show small gaps.")
    else:
        st.info("Pick two years and a picture style, then press **Load imagery**. The Vegetation view makes cleared land much easier to see.")

elif view == VIEWS[3]:
    g1, g2 = st.columns([1.6, 1])
    g1.pyplot(fig_year(data))
    g2.pyplot(fig_compare(data))
    h1, h2 = st.columns(2)
    h1.pyplot(fig_cum(data))
    h2.pyplot(fig_zones(data))
    if al["covered"]:
        st.pyplot(fig_month(data))
    else:
        st.info("No live-alert coverage at this latitude. Yearly history and the legality check still work.")

elif view == VIEWS[4]:
    for z, (r, s_, t) in data["legal"].items():
        st.markdown("<div class='vcard' style='border-color:%s'><b>%s</b>%s</div>"
                    % (SEVCOL[s_], LABELS[z], _html.escape(t)), unsafe_allow_html=True)
    rows = [{"Zone": LABELS[z], "Natural forest loss (ha)": round(r["nat"], 1), "Other loss (ha)": round(r["non"], 1),
             "Now farm/town (ha)": round(r["farm"], 1), "Alerts this year (ha)": round(r["alert"], 1),
             "Fire-linked loss (ha)": round(r["fire"], 1)} for z, (r, s_, t) in data["legal"].items()]
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    st.markdown("**What to check next**")
    worst = max((v[1] for v in data["legal"].values()), key=lambda k: SEV[k])
    for x in NEXT[worst]:
        st.markdown("- " + x)
    st.info("Open the **📄 Report & downloads** section for the PDF, HTML, Excel and CSV files.")

elif view == VIEWS[5]:
    st.subheader("Report and downloads")
    m0 = default_meta()
    with st.expander("Report details: project title, guide and team (edit before preparing)"):
        meta = {k: st.text_input(lbl, m0[k], key="meta_" + k)
                for k, lbl in (("title", "Project title"), ("course", "Course"), ("guide", "Guide"), ("team", "Team members"))}
    if "title" not in meta:
        meta = m0
    li = st.session_state.get("last_img")
    use_img = False
    if li and li["key"][:3] == (round(data["lat"], 3), round(data["lon"], 3), data["radius"]):
        use_img = st.checkbox("Include the past vs present pictures from the imagery section (%d vs %d)" % (li["key"][3], li["key"][4]), value=True)
    else:
        st.caption("Tip: load pictures in the Past vs present imagery section first, and they can be added to the report.")
    sig = (data["addr"], data["radius"], tuple(data["a"]), tuple(data["b"]))
    if st.button("Prepare report files", type="primary"):
        try:
            with st.spinner("Building the PDF, HTML, Excel and CSV files..."):
                imag = li["im"] if use_img else None
                st.session_state["files"] = {"for": sig, "f": {
                    "pdf": make_pdf(data, meta, imag), "html": report_html(data, meta, imag).encode("utf-8"),
                    "xlsx": make_excel(data, meta, st.session_state.get("history", [])), "csv": make_csv(data)}}
        except Exception as ex:
            st.error("Could not build the files: " + str(ex)[:300])
    fs = st.session_state.get("files")
    if fs and fs["for"] == sig:
        nm = "".join(ch if ch.isalnum() else "_" for ch in data["addr"])[:40]
        c1, c2, c3, c4 = st.columns(4)
        c1.download_button("⬇️ PDF report", fs["f"]["pdf"], file_name="forest_report_%s.pdf" % nm, mime="application/pdf", use_container_width=True)
        c2.download_button("⬇️ HTML report", fs["f"]["html"], file_name="forest_report_%s.html" % nm, mime="text/html", use_container_width=True)
        c3.download_button("⬇️ Excel (all tables)", fs["f"]["xlsx"], file_name="forest_data_%s.xlsx" % nm,
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", use_container_width=True)
        c4.download_button("⬇️ CSV (loss per year)", fs["f"]["csv"], file_name="forest_loss_%s.csv" % nm, mime="text/csv", use_container_width=True)
        st.caption("The PDF holds the header, verdict, key numbers, findings, overview map, charts, legal table, protected areas, next steps and limits. Use it for submission.")
    else:
        st.info("Press **Prepare report files**, then download the PDF, HTML, Excel and CSV.")
    st.subheader("Places analysed in this session")
    hist = st.session_state.get("history", [])
    if hist:
        hd = pd.DataFrame(hist)
        st.dataframe(hd, use_container_width=True, hide_index=True)
        if len(hd) > 1:
            st.bar_chart(hd.set_index("Place")[["Past ha/yr", "Recent ha/yr"]])
        h1, h2 = st.columns(2)
        h1.download_button("⬇️ Comparison table (CSV)", hd.to_csv(index=False).encode("utf-8"), file_name="forest_comparison.csv", mime="text/csv", use_container_width=True)
        if h2.button("Clear this list", use_container_width=True):
            st.session_state["history"] = []; st.session_state["hist_sigs"] = set(); st.rerun()
    else:
        st.caption("Analyse several places and they will be compared here.")

else:
    st.markdown("""
**Sources:** Hansen Global Forest Change, GLAD-L alerts, Nature Trace natural forest (2020), WDPA protected areas, ESA WorldCover 2021, NASA FIRMS fire hotspots, Landsat 5/7/8/9 and Sentinel-2 (imagery comparison).

**How the verdict works:** loss and alerts are overlaid on protected-area boundaries. Loss inside strictly protected areas is flagged *likely illegal* unless mostly fire-linked. Loss in other protected areas, or natural forest lost outside them, is *needs verification*. Loss that was mostly not natural forest is *lower concern*.

**Limits:** the verdict cannot see permits, land titles or court orders, so it shows where to look and is not a legal finding. Loss includes plantation harvest. Alerts arrive days to a week late and cover only 30N-30S. The natural-forest map is for 2020. Imagery composites can have cloud gaps in rainy regions.
""")
