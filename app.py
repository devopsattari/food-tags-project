"""
Halal Lens v2 — food label checker (Streamlit)

Kaam kaise karta hai (how it works):
  1. AI (Groq — free plan) sirf label PARHTA hai: ingredients, halal logo, expiry date.
  2. Halal/haram faisla AI nahi karta — local reference list (INGREDIENT_DB) aur
     saaf rules se hota hai, taa ke har result ka saboot (evidence) dikh sake.
  3. Barcode ho to Open Food Facts se bhi ingredients mil sakte hain.
  4. Bina API key ke bhi chalta hai: ingredients text paste karein.

API key: .streamlit/secrets.toml ya environment variable mein rakhein:
  GROQ_API_KEY = "gsk_..."      (free key: https://console.groq.com/keys)
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import re
from dataclasses import dataclass, field, asdict
from datetime import date, datetime

import requests
import streamlit as st
from PIL import Image, ImageOps

APP_VERSION = "2.1"

# ---------------------------------------------------------------------------
# Logo — 4 options. Pasand ka logo chunne ke liye LOGO_CHOICE badlein: "A", "B", "C" ya "D".
#   A = Lens + chaand (hilal)   B = Lens + check mark
#   C = Islami 8-kona sitara + lens   D = Food label + lens
# ---------------------------------------------------------------------------
LOGO_CHOICE = "D"

_LOGO_GRAD = '<defs><linearGradient id="hlg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0e7a4c"/><stop offset="1" stop-color="#063d27"/></linearGradient></defs>'

LOGOS = {
    'A': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">' + _LOGO_GRAD + '<rect width="64" height="64" rx="16" fill="url(#hlg)"/><path d="M26.66 18.51 A8.5 8.5 0 1 0 35.06 29.70 A7 7 0 0 1 26.66 18.51 Z" fill="#e8b931"/><circle cx="27" cy="27" r="14.5" fill="none" stroke="#fff" stroke-width="4.5"/><line x1="37.5" y1="37.5" x2="49" y2="49" stroke="#fff" stroke-width="7" stroke-linecap="round"/><circle cx="34.5" cy="21" r="1.5" fill="#e8b931"/></svg>',
    'B': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">' + _LOGO_GRAD + '<rect width="64" height="64" rx="16" fill="url(#hlg)"/><circle cx="27" cy="27" r="15" fill="rgba(255,255,255,.12)" stroke="#e8b931" stroke-width="4.5"/><path d="M19.5 27.5 L25 33 L35 21.5" fill="none" stroke="#fff" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/><line x1="38" y1="38" x2="49" y2="49" stroke="#e8b931" stroke-width="7" stroke-linecap="round"/></svg>',
    'C': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">' + _LOGO_GRAD + '<rect x="10.5" y="10.5" width="43" height="43" rx="3" fill="url(#hlg)"/><rect x="10.5" y="10.5" width="43" height="43" rx="3" fill="url(#hlg)" transform="rotate(45 32 32)"/><rect x="15" y="15" width="34" height="34" rx="2" fill="none" stroke="#e8b931" stroke-width="1.5"/><rect x="15" y="15" width="34" height="34" rx="2" fill="none" stroke="#e8b931" stroke-width="1.5" transform="rotate(45 32 32)"/><circle cx="30" cy="30" r="9" fill="#0a5233" stroke="#fff" stroke-width="3.8"/><line x1="36.6" y1="36.6" x2="43" y2="43" stroke="#fff" stroke-width="5" stroke-linecap="round"/></svg>',
    'D': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">' + _LOGO_GRAD + '<rect width="64" height="64" rx="16" fill="url(#hlg)"/><g transform="rotate(-7 28 30)"><rect x="13" y="11" width="29" height="38" rx="4.5" fill="#fffdf7"/><rect x="16.5" y="14.5" width="22" height="7" rx="2" fill="#e8b931"/><rect x="16.5" y="25" width="20" height="2.6" rx="1.3" fill="#d6dccf"/><rect x="16.5" y="30" width="14" height="2.6" rx="1.3" fill="#d6dccf"/><rect x="16.5" y="35" width="18" height="2.6" rx="1.3" fill="#d6dccf"/></g><circle cx="38" cy="38" r="9.5" fill="rgba(255,255,255,.35)" stroke="#e8b931" stroke-width="4"/><line x1="45" y1="45" x2="52" y2="52" stroke="#e8b931" stroke-width="6" stroke-linecap="round"/></svg>',
}

LOGO_SVG = LOGOS.get(LOGO_CHOICE, LOGOS["A"])
LOGO_URI = "data:image/svg+xml;base64," + base64.b64encode(LOGO_SVG.encode()).decode()


def logo_img(size: int, cls: str = "") -> str:
    return f'<img src="{LOGO_URI}" width="{size}" height="{size}" class="{cls}" alt="Halal Lens logo">'

st.set_page_config(page_title="Halal Lens", page_icon=LOGO_SVG, layout="wide")

# ---------------------------------------------------------------------------
# 1. Translations (English / اردو)
# ---------------------------------------------------------------------------
TEXT = {
    "en": {
        "tagline": "Reads a food label, then checks each ingredient against a reference list. Evidence is shown for every flag.",
        "tab_scan": "Check a product", "tab_lookup": "E-number lookup", "tab_history": "History", "tab_about": "About",
        "input_method": "How do you want to check?",
        "m_camera": "Camera", "m_upload": "Upload photo", "m_text": "Paste ingredients", "m_barcode": "Barcode",
        "take_photo": "Take a clear photo of the ingredients and any halal logo",
        "upload_photo": "Upload one or more label photos (front + back)",
        "paste_label": "Paste the ingredients text",
        "paste_ph": "e.g. Sugar, glucose syrup, gelatin, citric acid (E330), emulsifier (E471)...",
        "expiry_opt": "Expiry / best-before date (optional)",
        "logo_opt": "Halal logo / certifier on pack (optional)",
        "barcode": "Barcode number", "market": "Where was it bought? (optional)",
        "analyze": "Analyze", "new_scan": "New check", "home": "Home",
        "reading": "Reading the label…", "no_key": "No AI key found. Use 'Paste ingredients' or 'Barcode', or add a key in the sidebar.",
        "verdict": "Result", "evidence": "Evidence summary",
        "ingredients": "Ingredients", "certification": "Certification", "expiry": "Expiry",
        "ing_detail": "Ingredient-by-ingredient evidence", "read_text": "Text read from the label",
        "download": "Download report", "provider_used": "Read by",
        "disclaimer": "First-pass information only — not a religious ruling (fatwa). Check with a trusted certifier or scholar.",
        "lookup_ph": "Type an E-number or ingredient, e.g. E471, gelatin, carmine",
        "history_empty": "No checks yet in this session.", "dl_history": "Download history (CSV)", "clear_history": "Clear history",
        "settings": "Settings", "language": "Language", "provider": "AI provider for photos",
        "key_ok": "key found", "key_missing": "no key", "enter_key": "Paste an API key (only for this session)",
        "model": "Model name (advanced)", "samples": "Try a sample (no AI needed)",
        "not_found_off": "Barcode not found in Open Food Facts. Try a photo instead.",
        "off_source": "Ingredients from Open Food Facts (community data — compare with the pack).",
        "unknown_items": "Not in reference list (check manually)",
        "feedback": "Something wrong? Note it here (saved with the history)",
        "hero_badge": "Halal food label checker", "hero_title": "Is it halal?", "hero_title2": "Scan the label and see.",
        "hero_sub": "Take a photo of any food pack. Halal Lens reads the ingredients, flags haram and doubtful E-numbers, spots the halal logo and checks the expiry date — with the reason for every flag.",
        "hero_sub_short": "Halal food label checker — ingredients, E-numbers, halal logo and expiry date.",
        "chip1": "Photo scan", "chip2": "E-number check", "chip3": "Halal logo", "chip4": "Expiry date",
        "stat1": "ingredient names", "stat2": "E-numbers", "stat3": "certifiers known",
        "how_title": "How it works",
        "s1": "Snap or upload", "s1d": "A clear photo of the ingredients list (and the halal logo, if any). No camera? Paste the text or type a barcode.",
        "s2": "AI reads the label", "s2d": "A free Groq vision model copies the ingredients, logo and expiry date. It never decides halal or haram.",
        "s3": "Rules give the verdict", "s3d": "Each ingredient is matched to the reference list, so you see exactly why something is haram, doubtful or fine.",
        "footer": "helping Muslims check packaged food before they buy.",
    },
    "ur": {
        "tagline": "یہ ایپ لیبل پڑھ کر ہر جزو کو حوالہ فہرست سے ملاتی ہے، اور ہر نتیجے کا ثبوت دکھاتی ہے۔",
        "tab_scan": "پروڈکٹ چیک کریں", "tab_lookup": "ای نمبر تلاش", "tab_history": "ہسٹری", "tab_about": "معلومات",
        "input_method": "کیسے چیک کرنا چاہتے ہیں؟",
        "m_camera": "کیمرہ", "m_upload": "تصویر اپلوڈ", "m_text": "اجزاء پیسٹ کریں", "m_barcode": "بارکوڈ",
        "take_photo": "اجزاء اور حلال لوگو کی صاف تصویر لیں",
        "upload_photo": "لیبل کی ایک یا زیادہ تصاویر اپلوڈ کریں",
        "paste_label": "اجزاء کا متن پیسٹ کریں",
        "paste_ph": "مثلاً: Sugar, gelatin, E471 ...",
        "expiry_opt": "ایکسپائری تاریخ (اختیاری)",
        "logo_opt": "پیک پر حلال لوگو / ادارہ (اختیاری)",
        "barcode": "بارکوڈ نمبر", "market": "کہاں سے خریدا؟ (اختیاری)",
        "analyze": "چیک کریں", "new_scan": "نیا چیک", "home": "ہوم",
        "reading": "لیبل پڑھا جا رہا ہے…", "no_key": "AI کی کوئی key نہیں ملی۔ 'اجزاء پیسٹ کریں' یا 'بارکوڈ' استعمال کریں، یا سائیڈبار میں key ڈالیں۔",
        "verdict": "نتیجہ", "evidence": "ثبوت کا خلاصہ",
        "ingredients": "اجزاء", "certification": "سرٹیفکیشن", "expiry": "ایکسپائری",
        "ing_detail": "ہر جزو کا ثبوت", "read_text": "لیبل سے پڑھا گیا متن",
        "download": "رپورٹ ڈاؤنلوڈ کریں", "provider_used": "پڑھنے والا",
        "disclaimer": "یہ صرف ابتدائی معلومات ہیں، فتویٰ نہیں۔ کسی معتبر ادارے یا عالم سے تصدیق کریں۔",
        "lookup_ph": "ای نمبر یا جزو لکھیں، مثلاً E471، gelatin",
        "history_empty": "اس سیشن میں ابھی کوئی چیک نہیں ہوا۔", "dl_history": "ہسٹری ڈاؤنلوڈ (CSV)", "clear_history": "ہسٹری صاف کریں",
        "settings": "سیٹنگز", "language": "زبان", "provider": "تصویر کے لیے AI",
        "key_ok": "key موجود ہے", "key_missing": "key نہیں", "enter_key": "API key پیسٹ کریں (صرف اس سیشن کے لیے)",
        "model": "ماڈل کا نام (ایڈوانسڈ)", "samples": "نمونہ آزمائیں (AI کی ضرورت نہیں)",
        "not_found_off": "یہ بارکوڈ Open Food Facts میں نہیں ملا۔ تصویر سے کوشش کریں۔",
        "off_source": "اجزاء Open Food Facts سے لیے گئے ہیں (پیک سے ملا لیں)۔",
        "unknown_items": "فہرست میں نہیں (خود چیک کریں)",
        "feedback": "کچھ غلط لگا؟ یہاں لکھیں (ہسٹری میں محفوظ ہوگا)",
        "hero_badge": "حلال فوڈ لیبل چیکر", "hero_title": "کیا یہ حلال ہے؟", "hero_title2": "لیبل اسکین کریں اور جانیں",
        "hero_sub": "کسی بھی کھانے کے پیکٹ کی تصویر لیں — حلال لینز اجزاء پڑھ کر حرام اور مشکوک ای نمبرز، حلال لوگو اور ایکسپائری تاریخ فوراً چیک کرتا ہے۔",
        "hero_sub_short": "حلال فوڈ لیبل چیکر — اجزاء، ای نمبرز، حلال لوگو اور ایکسپائری۔",
        "chip1": "تصویر اسکین", "chip2": "ای نمبر چیک", "chip3": "حلال لوگو", "chip4": "ایکسپائری",
        "stat1": "اجزاء کے نام", "stat2": "ای نمبرز", "stat3": "حلال ادارے",
        "how_title": "یہ کیسے کام کرتا ہے",
        "s1": "تصویر لیں یا اپلوڈ کریں", "s1d": "اجزاء کی فہرست اور حلال لوگو کی صاف تصویر۔ کیمرہ نہیں؟ متن پیسٹ کریں یا بارکوڈ لکھیں۔",
        "s2": "AI لیبل پڑھتا ہے", "s2d": "Groq کا مفت ماڈل اجزاء، لوگو اور تاریخ پڑھتا ہے۔ حلال یا حرام کا فیصلہ AI نہیں کرتا۔",
        "s3": "قواعد سے فیصلہ", "s3d": "ہر جزو کو حوالہ فہرست سے ملایا جاتا ہے، تاکہ آپ وجہ دیکھ سکیں۔",
        "footer": "مسلمانوں کے لیے پیکٹ والا کھانا خریدنے سے پہلے چیک کرنے کا آسان طریقہ۔",
    },
}

STATUS_LABEL = {
    "haram": {"en": "Haram", "ur": "حرام"},
    "doubtful": {"en": "Doubtful (mashbooh)", "ur": "مشکوک"},
    "ok": {"en": "Generally OK", "ur": "عموماً درست"},
    "unknown": {"en": "Not in list", "ur": "فہرست میں نہیں"},
}
STATUS_COLOR = {"haram": "#b42318", "doubtful": "#b54708", "ok": "#067647", "unknown": "#667085"}

# ---------------------------------------------------------------------------
# 2. Reference data (starter list — NOT reviewed by a scholar/certifier)
#    plant_ok=True: agar label kahe ke source plant/vegetable hai to OK ho jata hai.
# ---------------------------------------------------------------------------
INGREDIENT_DB = [
    # --- Haram ---
    {"name": "Pork / pig derivatives", "aliases": ["pork", "pig", "porcine", "swine", "lard", "bacon", "ham", "pork gelatin", "pork gelatine", "pork fat"], "e": None, "status": "haram", "note": "Pork and all pig-derived ingredients are prohibited."},
    {"name": "Alcohol (as an ingredient)", "aliases": ["alcohol", "ethanol", "ethyl alcohol", "wine", "beer", "rum", "brandy", "whisky", "whiskey", "liqueur", "sherry", "cognac", "mirin", "sake"], "e": "E1510", "status": "haram", "note": "Intoxicating drinks and added alcohol are prohibited."},
    {"name": "Blood products", "aliases": ["blood", "blood plasma", "blood powder"], "e": None, "status": "haram", "note": "Blood is prohibited."},
    # --- Doubtful (source decides) ---
    {"name": "Gelatin (source not stated)", "aliases": ["gelatin", "gelatine"], "e": "E441", "status": "doubtful", "note": "Can come from pork, non-halal beef, halal beef or fish. Ask for source or certification."},
    {"name": "Beef gelatin", "aliases": ["beef gelatin", "bovine gelatin", "beef gelatine", "bovine gelatine"], "e": None, "status": "doubtful", "note": "Halal only if the animal was slaughtered halal. Look for certification."},
    {"name": "Fish gelatin", "aliases": ["fish gelatin", "fish gelatine", "marine gelatin"], "e": None, "status": "ok", "note": "Fish gelatin is generally accepted."},
    {"name": "Halal gelatin", "aliases": ["halal gelatin", "halal gelatine", "halal beef gelatin"], "e": None, "status": "ok", "note": "Labelled halal — confirm the certifier."},
    {"name": "Collagen", "aliases": ["collagen", "hydrolysed collagen", "hydrolyzed collagen"], "e": None, "status": "doubtful", "note": "Animal source; same question as gelatin."},
    {"name": "Carmine / cochineal", "aliases": ["carmine", "cochineal", "carminic acid", "crimson lake", "natural red 4"], "e": "E120", "status": "doubtful", "note": "Made from insects. Scholars differ; check your school/certifier."},
    {"name": "Shellac", "aliases": ["shellac", "confectioner's glaze", "glazing agent shellac"], "e": "E904", "status": "doubtful", "note": "Insect resin. Many accept it, some do not."},
    {"name": "Mono- and diglycerides of fatty acids", "aliases": ["mono- and diglycerides", "mono and diglycerides", "monoglycerides", "diglycerides", "mono- and di-glycerides"], "e": "E471", "status": "doubtful", "note": "Can be plant or animal fat. OK if 'vegetable' source or certified.", "plant_ok": True},
    {"name": "Esters of mono/diglycerides", "aliases": ["acetic acid esters", "lactic acid esters", "citric acid esters", "datem"], "e": "E472", "status": "doubtful", "note": "Fat source may be animal.", "plant_ok": True},
    {"name": "Sucrose esters / sucroglycerides", "aliases": ["sucrose esters", "sucroglycerides"], "e": "E473", "status": "doubtful", "note": "Fat source may be animal.", "plant_ok": True},
    {"name": "Polyglycerol esters", "aliases": ["polyglycerol esters", "pgpr", "polyglycerol polyricinoleate"], "e": "E475", "status": "doubtful", "note": "Usually plant (castor oil) — check source.", "plant_ok": True},
    {"name": "Sodium/calcium stearoyl lactylate", "aliases": ["sodium stearoyl lactylate", "calcium stearoyl lactylate", "ssl", "csl"], "e": "E481", "status": "doubtful", "note": "Stearic acid may be animal.", "plant_ok": True},
    {"name": "Sorbitan esters (polysorbates)", "aliases": ["polysorbate", "polysorbate 80", "polysorbate 60", "sorbitan monostearate", "tween"], "e": "E491", "status": "doubtful", "note": "Fatty acid may be animal.", "plant_ok": True},
    {"name": "Glycerol / glycerin", "aliases": ["glycerol", "glycerin", "glycerine"], "e": "E422", "status": "doubtful", "note": "Can be from animal fat or plant oil.", "plant_ok": True},
    {"name": "Stearic acid / stearates", "aliases": ["stearic acid", "magnesium stearate", "calcium stearate"], "e": "E570", "status": "doubtful", "note": "Can be from animal fat.", "plant_ok": True},
    {"name": "Fatty acid salts", "aliases": ["salts of fatty acids"], "e": "E470", "status": "doubtful", "note": "Fat source may be animal.", "plant_ok": True},
    {"name": "L-cysteine", "aliases": ["l-cysteine", "cysteine", "l cysteine"], "e": "E920", "status": "doubtful", "note": "Can come from human hair or feathers; synthetic/microbial is fine."},
    {"name": "Bone phosphate", "aliases": ["bone phosphate", "bone char", "edible bone phosphate"], "e": "E542", "status": "doubtful", "note": "Made from animal bones."},
    {"name": "Flavour enhancers (ribonucleotides)", "aliases": ["disodium inosinate", "disodium guanylate", "disodium ribonucleotides", "ribonucleotides"], "e": "E631", "status": "doubtful", "note": "Can be from meat/fish or microbial fermentation."},
    {"name": "Lanolin", "aliases": ["lanolin", "wool fat"], "e": "E913", "status": "doubtful", "note": "From sheep wool; used for vitamin D3 too."},
    {"name": "Rennet / animal enzymes", "aliases": ["rennet", "animal rennet", "pepsin", "lipase", "enzymes", "animal enzymes"], "e": None, "status": "doubtful", "note": "Enzymes in cheese/whey may be from non-halal animals. Microbial is fine.", "plant_ok": True},
    {"name": "Whey / cheese", "aliases": ["whey", "whey powder", "cheese", "cheese powder"], "e": None, "status": "doubtful", "note": "Depends on the rennet used in cheese making."},
    {"name": "Animal fat / shortening", "aliases": ["animal fat", "tallow", "beef fat", "suet", "shortening", "dripping"], "e": None, "status": "doubtful", "note": "Animal fat needs halal slaughter; 'shortening' may be animal.", "plant_ok": True},
    {"name": "Flavourings", "aliases": ["natural flavouring", "natural flavourings", "natural flavor", "natural flavors", "natural flavour", "flavouring", "flavourings", "flavoring", "flavorings", "artificial flavour", "artificial flavor", "flavour", "flavor"], "e": None, "status": "doubtful", "note": "May use alcohol as carrier or animal source. Source not stated."},
    {"name": "Vanilla extract", "aliases": ["vanilla extract", "pure vanilla extract"], "e": None, "status": "doubtful", "note": "Usually extracted in alcohol. Vanillin / vanilla powder is fine."},
    {"name": "Vitamin D3 / A (carrier)", "aliases": ["vitamin d3", "cholecalciferol", "retinyl palmitate"], "e": None, "status": "doubtful", "note": "May come from lanolin/fish or use a gelatin carrier."},
    # --- Generally OK ---
    {"name": "Lecithin", "aliases": ["lecithin", "soy lecithin", "soya lecithin", "sunflower lecithin"], "e": "E322", "status": "ok", "note": "Usually from soy or sunflower."},
    {"name": "Citric acid", "aliases": ["citric acid"], "e": "E330", "status": "ok", "note": "Produced by fermentation. Generally permissible."},
    {"name": "Raising agents", "aliases": ["sodium bicarbonate", "baking soda", "raising agent", "sodium carbonates", "ammonium bicarbonate"], "e": "E500", "status": "ok", "note": "Mineral salts."},
    {"name": "Ascorbic acid (vitamin C)", "aliases": ["ascorbic acid", "vitamin c"], "e": "E300", "status": "ok", "note": "Synthetic or plant."},
    {"name": "Pectin", "aliases": ["pectin"], "e": "E440", "status": "ok", "note": "From fruit."},
    {"name": "Agar", "aliases": ["agar", "agar agar"], "e": "E406", "status": "ok", "note": "From seaweed; a gelatin replacement."},
    {"name": "Carrageenan", "aliases": ["carrageenan"], "e": "E407", "status": "ok", "note": "From seaweed."},
    {"name": "Xanthan gum", "aliases": ["xanthan gum", "xanthan"], "e": "E415", "status": "ok", "note": "Microbial fermentation."},
    {"name": "Guar gum", "aliases": ["guar gum"], "e": "E412", "status": "ok", "note": "Plant."},
    {"name": "Locust bean gum", "aliases": ["locust bean gum", "carob gum"], "e": "E410", "status": "ok", "note": "Plant."},
    {"name": "Gum arabic", "aliases": ["gum arabic", "acacia gum"], "e": "E414", "status": "ok", "note": "Plant."},
    {"name": "Sorbates / benzoates", "aliases": ["sorbic acid", "potassium sorbate", "sodium benzoate"], "e": "E202", "status": "ok", "note": "Synthetic preservatives."},
    {"name": "Caramel colour", "aliases": ["caramel colour", "caramel color", "caramel"], "e": "E150", "status": "ok", "note": "Heated sugar."},
    {"name": "Curcumin / turmeric", "aliases": ["curcumin", "turmeric"], "e": "E100", "status": "ok", "note": "Plant colour."},
    {"name": "Beta-carotene", "aliases": ["beta-carotene", "beta carotene", "carotenes"], "e": "E160a", "status": "ok", "note": "Plant/synthetic; rarely has gelatin carrier."},
    {"name": "Paprika extract", "aliases": ["paprika extract", "paprika oleoresin"], "e": "E160c", "status": "ok", "note": "Plant."},
    {"name": "Synthetic colours", "aliases": ["tartrazine", "sunset yellow", "allura red", "brilliant blue", "ponceau 4r"], "e": "E102", "status": "ok", "note": "Synthetic dyes (health warnings may apply)."},
    {"name": "Monosodium glutamate", "aliases": ["monosodium glutamate", "msg"], "e": "E621", "status": "ok", "note": "Fermentation."},
    {"name": "Sweeteners", "aliases": ["aspartame", "sucralose", "acesulfame k", "acesulfame potassium", "stevia", "steviol glycosides", "sorbitol", "maltitol", "xylitol", "sugar alcohol"], "e": "E951", "status": "ok", "note": "Synthetic or plant."},
    {"name": "Vinegar", "aliases": ["vinegar", "spirit vinegar", "malt vinegar", "wine vinegar", "apple cider vinegar"], "e": "E260", "status": "ok", "note": "Most scholars accept vinegar (alcohol fully changed)."},
    {"name": "Vegetable oils", "aliases": ["palm oil", "vegetable oil", "sunflower oil", "canola oil", "rapeseed oil", "soybean oil", "coconut oil", "olive oil", "corn oil", "cocoa butter", "palm kernel oil", "vegetable fat"], "e": None, "status": "ok", "note": "Plant fats."},
    {"name": "Basic plant & dairy foods", "aliases": ["sugar", "wheat flour", "flour", "salt", "milk", "milk powder", "skimmed milk", "cocoa", "cocoa powder", "cocoa mass", "glucose syrup", "glucose", "dextrose", "starch", "corn starch", "maize starch", "modified starch", "rice", "water", "eggs", "egg", "honey", "butter", "cream", "yeast", "fruit", "strawberry puree", "live cultures", "lactic acid", "malic acid", "tapioca", "oats", "nuts", "peanuts", "hazelnuts", "almonds", "soy", "soya", "maltodextrin", "invert sugar", "dextrin", "casein", "sodium caseinate", "lactose", "fructose"], "e": None, "status": "ok", "note": "Plant, mineral or dairy basics."},
]

# E-numbers that belong to a family (e.g. E472a–f, E631/E627/E635) map to the same entry
E_FAMILY = {
    "E470A": "E470", "E470B": "E470", "E472A": "E472", "E472B": "E472", "E472C": "E472", "E472D": "E472", "E472E": "E472", "E472F": "E472",
    "E474": "E473", "E476": "E475", "E477": "E475", "E482": "E481", "E483": "E481", "E492": "E491", "E493": "E491", "E494": "E491", "E495": "E491",
    "E432": "E491", "E433": "E491", "E434": "E491", "E435": "E491", "E436": "E491",
    "E627": "E631", "E635": "E631", "E572": "E570", "E120": "E120", "E1510": "E1510",
    "E501": "E500", "E503": "E500", "E200": "E202", "E211": "E202", "E150A": "E150", "E150B": "E150", "E150C": "E150", "E150D": "E150",
    "E110": "E102", "E129": "E102", "E133": "E102", "E124": "E102", "E955": "E951", "E950": "E951", "E960": "E951", "E420": "E951", "E965": "E951", "E967": "E951",
    "E160": "E160a", "E270": "E330", "E296": "E330", "E1422": "E330", "E1442": "E330", "E1404": "E330",
}

PLANT_WORDS = ["vegetable", "plant", "soy", "soya", "palm", "sunflower", "rapeseed", "canola", "non-animal", "vegan", "microbial", "castor"]
PORK_WORDS = ["pork", "pig", "porcine", "swine"]

CERTIFIERS = {
    "JAKIM": "Malaysia", "MUI": "Indonesia", "BPJPH": "Indonesia", "PHA": "Pakistan (Punjab Halal Authority)",
    "PHDA": "Pakistan", "PSQCA": "Pakistan", "SANHA": "Pakistan / South Africa", "IFANCA": "USA", "ISNA": "USA / Canada",
    "HFA": "UK (Halal Food Authority)", "HMC": "UK (Halal Monitoring Committee)", "ESMA": "UAE", "MUIS": "Singapore",
    "HFCE": "Europe", "HCA": "Australia", "AFIC": "Australia", "SFDA": "Saudi Arabia", "GAC": "GCC", "HALAL": "Generic halal mark",
}
MARKET_AUTHORITIES = {
    "Pakistan": "PHA (Punjab Halal Authority), PSQCA / PHDA, SANHA",
    "Malaysia": "JAKIM", "Indonesia": "BPJPH / MUI", "UAE": "ESMA / MoIAT", "Saudi Arabia": "SFDA",
    "UK": "HFA, HMC", "USA": "IFANCA, ISNA", "Singapore": "MUIS", "Other": "Check the local religious authority",
}

# Demo samples (fictional products) — work without any AI key
SAMPLES = {
    "Choco Crunch Biscuits": {"ingredients": "Wheat flour, sugar, palm oil, cocoa powder, soy lecithin (E322), salt, raising agent (E500).", "logo": "JAKIM HALAL", "expiry": "See printed date", "color": "#8a5a2b"},
    "Fruity Gummy Bears": {"ingredients": "Sugar, glucose syrup, pork gelatin, citric acid, carmine (E120), natural flavouring.", "logo": "", "expiry": "See printed date", "color": "#c0392b"},
    "Creamy Yogurt Dessert": {"ingredients": "Milk, sugar, gelatin, emulsifier (E471), strawberry puree, live cultures.", "logo": "", "expiry": "12/03/2025", "color": "#d16b8f"},
}

# ---------------------------------------------------------------------------
# 3. Data classes
# ---------------------------------------------------------------------------
@dataclass
class IngredientHit:
    text: str
    matched: str
    status: str
    note: str
    how: str  # "exact", "E-number", "plant source stated", ...


@dataclass
class Result:
    product: str = ""
    source: str = ""            # camera / upload / text / barcode / sample
    provider: str = ""
    ingredients_text: str = ""
    hits: list = field(default_factory=list)
    unknown: list = field(default_factory=list)
    logo_text: str = ""
    certifier: str = ""
    expiry_text: str = ""
    expiry_date: str = ""
    expiry_status: str = ""     # valid / expired / soon / unreadable / not_given
    verdict: str = ""           # avoid / caution / likely_ok / unknown
    reasons: list = field(default_factory=list)
    market: str = ""
    checked_at: str = ""
    warnings: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# 4. Ingredient analysis (deterministic — no AI)
# ---------------------------------------------------------------------------
def _build_alias_index():
    idx = []
    for entry in INGREDIENT_DB:
        for alias in entry["aliases"]:
            pattern = re.compile(r"(?<![a-z])" + re.escape(alias.lower()) + r"(?![a-z])")
            idx.append((len(alias), pattern, entry))
    idx.sort(key=lambda t: -t[0])  # longest alias first = most specific match
    return idx


ALIAS_INDEX = _build_alias_index()
E_INDEX = {e["e"].upper(): e for e in INGREDIENT_DB if e["e"]}
E_REGEX = re.compile(r"(?:\b(?:e|ins)\s?-?\s?(\d{3,4}[a-f]?)\b)|(?:\(\s*(\d{3,4}[a-f]?)\s*\))", re.I)


def lookup_e_number(code: str):
    code = code.upper().replace(" ", "").replace("-", "")
    if not code.startswith("E"):
        code = "E" + code
    if code in E_INDEX:
        return E_INDEX[code]
    base = E_FAMILY.get(code) or E_FAMILY.get(code.rstrip("ABCDEF"))
    if base and base.upper() in E_INDEX:
        return E_INDEX[base.upper()]
    stripped = re.sub(r"[a-fA-F]$", "", code)
    return E_INDEX.get(stripped)


def split_ingredients(text: str) -> list[str]:
    text = re.sub(r"(?i)^\s*(ingredients?|contains|اجزاء)\s*[:\-]", "", text.strip())
    text = re.sub(r"\[|\]|\{|\}", ",", text)
    parts = re.split(r"[,;•·\n]|\.\s", text)
    clean = []
    for p in parts:
        p = re.sub(r"\(\s*(\d{3,4}[a-fA-F]?)\s*\)", r" E\1 ", p)   # "(471)" -> "E471"
        p = re.sub(r"[()]", " ", p)
        p = re.sub(r"\d+(\.\d+)?\s?%", "", p)          # remove percentages
        p = re.sub(r"\s+", " ", p).strip(" .:-*")
        if len(p) >= 2:
            clean.append(p)
    return clean


def analyze_segment(seg: str) -> IngredientHit | None:
    low = seg.lower()
    entry, how = None, ""
    for _, pattern, e in ALIAS_INDEX:
        if pattern.search(low):
            entry, how = e, "name match"
            break
    m = E_REGEX.search(seg)
    if m:
        code = m.group(1) or m.group(2)
        e_entry = lookup_e_number(code)
        # E-number wins if name match was only a generic word (e.g. "emulsifier (E471)")
        if e_entry and (entry is None or entry["status"] == "ok" and e_entry["status"] != "ok"):
            entry, how = e_entry, f"E-number E{code.upper()}"
    if entry is None:
        return None

    status, note = entry["status"], entry["note"]
    if any(re.search(rf"(?<![a-z]){w}(?![a-z])", low) for w in PORK_WORDS):
        status, how = "haram", how + " · pork source stated"
        note = "Label states a pig source."
    elif status == "doubtful" and entry.get("plant_ok") and any(w in low for w in PLANT_WORDS):
        status, how = "ok", how + " · plant source stated"
        note = "Label states a plant/microbial source, so the usual concern does not apply."
    elif status == "doubtful" and "halal" in low:
        status, how = "ok", how + " · labelled halal"
        note = "The label marks this ingredient as halal — confirm the certifier."
    return IngredientHit(text=seg, matched=entry["name"], status=status, note=note, how=how)


def analyze_ingredients(text: str):
    hits, unknown = [], []
    for seg in split_ingredients(text or ""):
        h = analyze_segment(seg)
        if h:
            hits.append(h)
        else:
            unknown.append(seg)
    return hits, unknown


# ---------------------------------------------------------------------------
# 5. Expiry date parsing (deterministic)
# ---------------------------------------------------------------------------
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _year(y: str) -> int:
    y = int(y)
    return y + 2000 if y < 100 else y


def parse_expiry(text: str):
    """Returns (date or None, note). Assumes day/month order (common in Pakistan)."""
    if not text:
        return None, ""
    t = text.lower().replace(",", " ")
    try:
        if m := re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", t):
            return date(int(m[1]), int(m[2]), int(m[3])), ""
        if m := re.search(r"(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{2,4})", t):
            a, b, y = int(m[1]), int(m[2]), _year(m[3])
            if a > 12:
                return date(y, b, a), ""
            if b > 12:
                return date(y, a, b), "Read as month/day."
            return date(y, b, a), "Read as day/month."
        if m := re.search(r"(\d{1,2})\s*([a-z]{3})[a-z]*\.?\s*(\d{2,4})", t):
            if m[2] in MONTHS:
                return date(_year(m[3]), MONTHS[m[2]], int(m[1])), ""
        if m := re.search(r"([a-z]{3})[a-z]*\.?\s*(\d{1,2})?\s*(\d{4})", t):
            if m[1] in MONTHS:
                return date(int(m[3]), MONTHS[m[1]], int(m[2] or 28)), ""
        if m := re.search(r"(?<!\d)(\d{1,2})[-/. ](\d{4}|\d{2})(?!\d)", t):   # MM/YYYY
            mo, y = int(m[1]), _year(m[2])
            if 1 <= mo <= 12:
                return date(y, mo, 28), "Only month and year given."
    except ValueError:
        pass
    return None, ""


def expiry_status(d: date | None, raw: str) -> str:
    if not raw:
        return "not_given"
    if d is None:
        return "unreadable"
    days = (d - date.today()).days
    if days < 0:
        return "expired"
    if days <= 14:
        return "soon"
    return "valid"


# ---------------------------------------------------------------------------
# 6. Certification + final verdict
# ---------------------------------------------------------------------------
def detect_certifier(logo_text: str) -> str:
    if not logo_text:
        return ""
    up = logo_text.upper()
    for code in CERTIFIERS:
        if code != "HALAL" and re.search(rf"\b{code}\b", up):
            return code
    if "HALAL" in up or "حلال" in logo_text:
        return "HALAL"
    return ""


def build_result(ingredients_text, logo_text="", expiry_text="", product="", source="", provider="", market="", warnings=None) -> Result:
    hits, unknown = analyze_ingredients(ingredients_text)
    exp_date, exp_note = parse_expiry(expiry_text)
    r = Result(
        product=product or "Unnamed product", source=source, provider=provider, ingredients_text=ingredients_text or "",
        hits=hits, unknown=unknown, logo_text=logo_text or "", certifier=detect_certifier(logo_text),
        expiry_text=expiry_text or "", expiry_date=exp_date.isoformat() if exp_date else "",
        expiry_status=expiry_status(exp_date, expiry_text), market=market or "",
        checked_at=datetime.now().strftime("%Y-%m-%d %H:%M"), warnings=list(warnings or []),
    )
    if exp_note:
        r.warnings.append(f"Expiry: {exp_note}")

    haram = [h.text for h in hits if h.status == "haram"]
    doubtful = [h.text for h in hits if h.status == "doubtful"]

    if not ingredients_text.strip():
        r.verdict = "unknown"
        r.reasons.append("No ingredients could be read. Take a closer, sharper photo of the ingredients list.")
    elif haram:
        r.verdict = "avoid"
        r.reasons.append("Haram ingredient found: " + ", ".join(haram) + ".")
    elif doubtful and not r.certifier:
        r.verdict = "caution"
        r.reasons.append("Doubtful ingredients with no halal logo: " + ", ".join(doubtful) + ".")
    elif doubtful and r.certifier:
        r.verdict = "likely_ok"
        r.reasons.append(f"Doubtful ingredients ({', '.join(doubtful)}) but a halal logo ({r.certifier}) is on the pack — the certifier is expected to have checked sources.")
    else:
        r.verdict = "likely_ok"
        r.reasons.append("No haram or doubtful ingredient found in the reference list.")

    if not r.certifier and r.verdict != "avoid":
        r.reasons.append("No halal certification mark detected.")
    if unknown and r.verdict == "likely_ok":
        r.reasons.append(f"{len(unknown)} ingredient(s) are not in the reference list — check them manually.")
    if r.expiry_status == "expired":
        r.reasons.append(f"Product is past its expiry date ({r.expiry_date}). Do not eat it.")
        r.verdict = "avoid"
    elif r.expiry_status == "soon":
        r.reasons.append(f"Expires soon ({r.expiry_date}).")
    return r


# ---------------------------------------------------------------------------
# 7. AI label reading (Groq, plain REST — koi extra SDK nahi)
# ---------------------------------------------------------------------------
EXTRACT_PROMPT = """You are reading a photo of a food package. Copy text EXACTLY as printed. Never guess or invent.
Return ONLY a JSON object with these keys:
{
  "readable": true/false,              // false if the photo is too blurry or not a food label
  "product_name": string or null,
  "ingredients_text": string or null,  // the full ingredients list, word for word, in English if printed in English
  "halal_logo_present": true/false,
  "halal_logo_text": string or null,   // text inside/near the halal logo, e.g. "JAKIM", "PHA", "HALAL"
  "expiry_text": string or null,       // ONLY the expiry / best before / use by date exactly as printed. Not the manufacture date.
  "notes": string or null              // anything that made reading hard
}
If something is not clearly visible, use null. Do not fill in dates or ingredients that you cannot read."""

# Groq vision models (sab Groq ke FREE plan par chalte hain, rate limit ke saath).
# Groq models badalta rehta hai — sidebar live check dikhata hai ke aap ki key par kaun sa available hai.
GROQ_VISION_MODELS = [
    {"id": "qwen/qwen3.8-27b", "label": "Qwen 3.8 · 27B  (recommended)", "max_images": 3, "note": "Free plan · newest · JSON mode"},
    {"id": "qwen/qwen3.6-27b", "label": "Qwen 3.6 · 27B", "max_images": 3, "note": "Free plan · previous version"},
    {"id": "meta-llama/llama-4-scout-17b-16e-instruct", "label": "Llama 4 Scout · 17B", "max_images": 5, "note": "Older model — may be retired"},
    {"id": "meta-models/muse-spark-open", "label": "Meta Muse Spark  (preview)", "max_images": 5, "note": "Limited preview — Groq se access chahiye"},
]
CUSTOM_MODEL = "__custom__"
GROQ_BASE = "https://api.groq.com/openai/v1"


def get_secret(name: str) -> str:
    try:
        val = st.secrets.get(name, "")
        if val:
            return str(val)
    except Exception:
        pass
    return os.environ.get(name, "")


def prepare_image(file_or_bytes) -> tuple[str, Image.Image]:
    """Fix rotation, resize, return base64 JPEG + preview image."""
    img = Image.open(file_or_bytes)
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((1600, 1600))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    return base64.b64encode(buf.getvalue()).decode(), img


def parse_json_loose(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise


def call_groq(images_b64: list[str], key: str, model: str) -> dict:
    content = [{"type": "text", "text": EXTRACT_PROMPT}]
    content += [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b}"}} for b in images_b64]
    payload = {"model": model, "messages": [{"role": "user", "content": content}], "temperature": 0,
               "max_completion_tokens": 2000, "response_format": {"type": "json_object"}}
    if model.startswith("qwen/"):
        payload["reasoning_effort"] = "none"   # thinking band — jaldi jawab, sirf JSON
    headers = {"Authorization": f"Bearer {key}"}
    resp = requests.post(f"{GROQ_BASE}/chat/completions", json=payload, headers=headers, timeout=60)
    # Agar model koi option qabool na kare to woh option hata kar dobara koshish
    for opt in ("reasoning_effort", "response_format"):
        if resp.status_code == 400 and opt in payload:
            payload.pop(opt)
            resp = requests.post(f"{GROQ_BASE}/chat/completions", json=payload, headers=headers, timeout=60)
    resp.raise_for_status()
    return parse_json_loose(resp.json()["choices"][0]["message"]["content"])


@st.cache_data(show_spinner=False, ttl=3600)
def read_label_cached(images_b64: tuple, model: str, key_hash: str, _key: str) -> dict:
    return call_groq(list(images_b64), _key, model)


@st.cache_data(show_spinner=False, ttl=3600)
def groq_available_models(key_hash: str, _key: str) -> list[str] | None:
    """Aap ki key par jo models available hain un ki list (None = check nahi ho saka)."""
    try:
        r = requests.get(f"{GROQ_BASE}/models", headers={"Authorization": f"Bearer {_key}"}, timeout=10)
        r.raise_for_status()
        return [m["id"] for m in r.json().get("data", []) if m.get("active", True)]
    except Exception:
        return None


def friendly_error(e: Exception) -> str:
    if isinstance(e, requests.HTTPError) and e.response is not None:
        code = e.response.status_code
        if code in (401, 403):
            return "Groq API key ghalat hai (401/403). Sidebar ya secrets mein key check karein."
        if code == 429:
            return "Free plan ki limit poori ho gayi (429). Ek minute baad koshish karein ya dusra model chunein."
        if code == 404:
            return "Ye model nahi mila (404) — shayad Groq ne band kar diya. Sidebar se dusra model chunein."
        return f"AI service error {code}: {e.response.text[:200]}"
    if isinstance(e, requests.Timeout):
        return "The AI service took too long. Try again or use a smaller photo."
    if isinstance(e, (json.JSONDecodeError, KeyError, IndexError)):
        return "The AI reply could not be understood. Try again or paste the ingredients."
    return f"Unexpected error: {e}"


# ---------------------------------------------------------------------------
# 8. Barcode lookup (Open Food Facts — free, no key)
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner=False, ttl=24 * 3600)
def lookup_barcode(code: str) -> dict | None:
    code = re.sub(r"\D", "", code)
    if len(code) < 8:
        return None
    url = f"https://world.openfoodfacts.org/api/v2/product/{code}.json"
    params = {"fields": "product_name,brands,ingredients_text,ingredients_text_en,labels_tags,labels,image_front_small_url,countries"}
    try:
        r = requests.get(url, params=params, timeout=15, headers={"User-Agent": f"HalalLens/{APP_VERSION} (streamlit app)"})
        data = r.json()
    except Exception:
        return None
    if data.get("status") != 1:
        return None
    return data.get("product", {})


# ---------------------------------------------------------------------------
# 9. UI helpers
# ---------------------------------------------------------------------------
PATTERN = ("url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='90' height='90' viewBox='0 0 90 90'%3E"
           "%3Cg fill='none' stroke='%23ffffff' stroke-opacity='0.07' stroke-width='1.3'%3E"
           "%3Crect x='25' y='25' width='40' height='40'/%3E%3Crect x='25' y='25' width='40' height='40' transform='rotate(45 45 45)'/%3E"
           "%3Ccircle cx='45' cy='45' r='12'/%3E%3C/g%3E%3C/svg%3E\")")

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=Noto+Nastaliq+Urdu:wght@400;600&display=swap');
:root { --g:#0b5d3b; --g-dark:#063d27; --gold:#e8b931; --bg:#f5f7f2; --ink:#14231b; --muted:#667085; }
.stApp { background: var(--bg); font-family: 'Plus Jakarta Sans', sans-serif; color: var(--ink); }
#MainMenu, footer { visibility: hidden; }
header[data-testid="stHeader"] { background: transparent; }
.block-container { padding-top: 1.2rem; max-width: 1180px; }
section[data-testid="stSidebar"] { background: #ffffff; border-right: 1px solid #e7ece5; }

/* ---------- Hero ---------- */
.hero { position: relative; overflow: hidden; border-radius: 26px; padding: 46px 44px; color: #fff; margin-bottom: 22px;
        background: PATTERN, radial-gradient(circle at 85% 20%, #148a59 0%, transparent 45%), linear-gradient(135deg, var(--g) 0%, var(--g-dark) 100%);
        box-shadow: 0 20px 45px -22px rgba(6,61,39,.55); }
.hero.compact { padding: 22px 28px; }
.hero.compact h1 { font-size: 1.9rem; }
.hero-text { max-width: 540px; position: relative; z-index: 2; }
.hero-badge { display: inline-block; background: rgba(255,255,255,.12); border: 1px solid rgba(255,255,255,.25); padding: 5px 14px;
              border-radius: 999px; font-size: .82rem; font-weight: 600; letter-spacing: .02em; }
.hero h1 { font-size: 3.1rem; font-weight: 800; line-height: 1.05; margin: 14px 0 10px 0; color: #fff; letter-spacing: -.02em; padding: 0; }
.hero h1 .gold { color: var(--gold); }
.hero-sub { font-size: 1.12rem; line-height: 1.6; opacity: .95; margin: 0 0 6px 0; }
.hero-ur { font-family: 'Noto Nastaliq Urdu', serif; direction: rtl; text-align: right; font-size: 1.02rem; line-height: 2.3; opacity: .88; margin: 4px 0 0 0; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 18px; }
.chips span { background: rgba(255,255,255,.1); border: 1px solid rgba(255,255,255,.2); padding: 7px 13px; border-radius: 12px; font-size: .88rem; font-weight: 600; }
.stats { display: flex; gap: 28px; margin-top: 22px; }
.stats b { display: block; font-size: 1.6rem; color: var(--gold); line-height: 1.1; }
.stats span { font-size: .8rem; opacity: .85; }

/* mock label being scanned */
.hero-art { position: absolute; right: 56px; top: 50%; transform: translateY(-50%) rotate(4deg); width: 230px; z-index: 1; }
.mock { background: #fffdf7; border-radius: 18px; padding: 18px; color: #333; box-shadow: 0 25px 40px -15px rgba(0,0,0,.45); position: relative; overflow: hidden; }
.mock .top { background: #c0392b; color: #fff; border-radius: 10px; padding: 10px; font-weight: 800; text-align: center; font-size: 1rem; }
.mock .ing { font-size: .68rem; font-weight: 800; margin: 12px 0 6px; letter-spacing: .08em; }
.mock .line { height: 7px; background: #e6e2d6; border-radius: 4px; margin: 6px 0; }
.mock .line.bad { background: #f3b4ad; width: 70%; }
.mock .line.warn { background: #f6d58e; width: 55%; }
.mock .seal { position: absolute; right: 14px; bottom: 14px; width: 46px; height: 46px; border-radius: 50%; border: 3px solid var(--g);
              color: var(--g); font-size: .55rem; font-weight: 800; display: flex; align-items: center; justify-content: center; }
.mock .scan { position: absolute; left: 0; right: 0; height: 3px; background: var(--gold); box-shadow: 0 0 18px 4px rgba(232,185,49,.7);
              animation: scan 2.6s ease-in-out infinite; }
@keyframes scan { 0% { top: 8%; } 50% { top: 88%; } 100% { top: 8%; } }
.lens { position: absolute; left: -38px; bottom: -26px; font-size: 4.2rem; transform: rotate(-12deg); filter: drop-shadow(0 10px 12px rgba(0,0,0,.35)); }

/* ---------- How it works ---------- */
.section-title { font-weight: 800; font-size: 1.35rem; margin: 6px 0 12px 0; color: var(--ink); }
.steps { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin-bottom: 22px; }
.step { background: #fff; border: 1px solid #e7ece5; border-radius: 18px; padding: 18px; box-shadow: 0 6px 18px -14px rgba(20,35,27,.35); }
.step .num { width: 34px; height: 34px; border-radius: 10px; background: #e8f3ec; color: var(--g); font-weight: 800;
             display: flex; align-items: center; justify-content: center; margin-bottom: 10px; }
.step b { display: block; margin-bottom: 4px; }
.step span { color: var(--muted); font-size: .9rem; line-height: 1.5; }

/* ---------- Tabs & buttons ---------- */
[data-testid="stTabs"] [role="tablist"], .stTabs [data-baseweb="tab-list"] { gap: 6px; background: #fff; padding: 6px; border-radius: 16px; border: 1px solid #e7ece5; }
[data-testid="stTabs"] [role="tab"], .stTabs [data-baseweb="tab"] { border-radius: 11px; padding: 8px 18px; font-weight: 600; height: auto; }
[data-testid="stTabs"] [role="tab"][aria-selected="true"] { background: var(--g); border-radius: 11px; }
[data-testid="stTabs"] [role="tab"][aria-selected="true"] p { color: #fff !important; }
[data-testid="stTabs"] [role="tablist"] { border-bottom: 1px solid #e7ece5 !important; }
[data-testid="stTabs"] [role="tablist"] > div:last-child[aria-hidden], [data-testid="stTabs"] [role="tab"]::after { display: none; }
[data-testid="stBaseButton-segmented_controlActive"], button[data-variant="segmented_control"][aria-checked="true"]
  { background: #e8f3ec !important; color: var(--g) !important; border-color: var(--g) !important; z-index: 1; }
[data-testid="stBaseButton-segmented_controlActive"] p, button[data-variant="segmented_control"][aria-checked="true"] p { color: var(--g) !important; font-weight: 700; }
button[data-variant="segmented_control"]:hover p { color: var(--g) !important; }
[data-testid="stRadioOption"][data-selected="true"] > div > div:first-child { background-color: var(--g) !important; border-color: var(--g) !important; }
[data-testid="stTab"] { box-shadow: none !important; border-bottom-color: transparent !important; }
[data-testid="stTab"]::before, [data-testid="stTab"]::after, [data-testid="stTab"] > span:last-child:empty { display: none !important; }
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] { display: none; }
button[kind="primary"], [data-testid="stBaseButton-primary"] { background: var(--g) !important; border-color: var(--g) !important;
        border-radius: 12px !important; font-weight: 700 !important; padding: .6rem 1rem !important; }
button[kind="primary"]:hover, [data-testid="stBaseButton-primary"]:hover { background: var(--g-dark) !important; }
button[kind="secondary"], [data-testid="stBaseButton-secondary"] { border-radius: 12px !important; }
[data-testid="stFileUploaderDropzone"] { border-radius: 16px; border: 2px dashed #b9d3c3; background: #fbfdfb; }

/* ---------- Samples ---------- */
.sample-top { border-radius: 12px; padding: 12px; color: #fff; font-weight: 800; font-size: 1.05rem; line-height: 1.2; }
.sample-top small { display: block; font-weight: 500; opacity: .9; font-size: .78rem; }
.sample-ing { font-size: .82rem; color: #475467; margin: 8px 2px 2px; line-height: 1.45; }

/* ---------- Results ---------- */
.hl-card { border: 1px solid #e7ece5; border-radius: 18px; padding: 16px 18px; background: #fff; height: 100%;
           box-shadow: 0 6px 18px -14px rgba(20,35,27,.35); border-top: 4px solid var(--c); }
.hl-card .lbl { font-size: .74rem; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; font-weight: 700; }
.hl-card .val { font-size: 1.2rem; font-weight: 800; margin: 6px 0 4px; color: var(--c); }
.hl-card .sub { font-size: .9rem; color: #344054; }
.hl-verdict { border-radius: 22px; padding: 22px 24px; margin: 4px 0 18px 0; display: flex; gap: 18px; align-items: flex-start; border: 1px solid; }
.hl-verdict .icon { font-size: 2.6rem; line-height: 1; }
.hl-verdict h2 { margin: 0 0 6px 0; font-size: 1.65rem; font-weight: 800; padding: 0; color: inherit; }
.hl-verdict .product { font-size: .85rem; opacity: .8; font-weight: 600; text-transform: uppercase; letter-spacing: .05em; }
.hl-badge { display: inline-block; padding: 3px 11px; border-radius: 999px; font-size: .76rem; font-weight: 700; color: #fff; }
.hl-row { padding: 11px 0; border-bottom: 1px solid #f0f2ee; }
.hl-muted { color: var(--muted); font-size: .85rem; }
.rtl { direction: rtl; text-align: right; }

.app-footer { text-align: center; color: var(--muted); font-size: .82rem; margin: 34px 0 10px; padding-top: 18px; border-top: 1px solid #e3e8e1; }
.side-brand { display: flex; align-items: center; gap: 10px; margin-bottom: 6px; }
.side-brand .logo { width: 44px; height: 44px; flex: 0 0 44px; filter: drop-shadow(0 6px 10px rgba(6,61,39,.25)); }
.side-brand b { font-size: 1.15rem; }
.hero-brand { display: flex; align-items: center; gap: 12px; }
.hero-logo { border-radius: 12px; box-shadow: 0 0 0 2px rgba(255,255,255,.18); vertical-align: middle; }
.hero.compact h1 .hero-logo { margin: -6px 6px 0 0; }
.foot-logo { vertical-align: -5px; margin-right: 2px; }

@media (max-width: 1250px) { .hero-art { right: 28px; width: 200px; } .hero-text { max-width: 500px; } }
@media (max-width: 1100px) { .hero-art { display: none; } .hero-text { max-width: 100%; } }
@media (max-width: 900px) {
  .hero { padding: 30px 24px; }
  .hero h1 { font-size: 2.2rem; }
  .steps { grid-template-columns: 1fr; }
  .stats { gap: 18px; }
}
/* ---------- Phones ---------- */
@media (max-width: 640px) {
  /* header ko apna background do taa ke "»" button content ke upar na tairay */
  header[data-testid="stHeader"] { background: var(--bg) !important; }
  .block-container { padding-top: 3.6rem !important; padding-left: .85rem !important; padding-right: .85rem !important; }
  .hero { padding: 24px 18px; border-radius: 20px; }
  .hero h1 { font-size: 1.85rem; }
  .hero.compact { padding: 18px; }
  .hero.compact h1 { font-size: 1.5rem; }
  .hero-sub { font-size: 1rem; }
  .chips span { font-size: .8rem; padding: 6px 10px; }
  .stats { gap: 14px; flex-wrap: wrap; }
  .stats b { font-size: 1.35rem; }
  /* tabs: scroll ki bajaye 2x2 grid mein wrap */
  [data-testid="stTabs"] [role="tablist"] { flex-wrap: wrap !important; overflow: visible !important; gap: 4px; }
  [data-testid="stTabs"] [role="tab"] { flex: 1 1 calc(50% - 4px); justify-content: center; padding: 8px 6px; margin: 0 !important; }
  [data-testid="stTabs"] [role="tab"] p { font-size: .85rem; white-space: nowrap; }
  /* "How do you want to check?" ke options bhi wrap hon */
  [data-testid="stButtonGroup"] [role="radiogroup"] { flex-wrap: wrap !important; gap: 6px; }
  [data-testid="stButtonGroup"] [role="radiogroup"] button { flex: 1 1 calc(50% - 6px); border-radius: 10px !important; margin: 0 !important; }
  .hl-verdict { padding: 16px; gap: 12px; }
  .hl-verdict h2 { font-size: 1.3rem; }
}
</style>
""".replace("PATTERN", PATTERN)

URDU_CSS = """<style>.stApp p, .stApp label, .stApp li, .hl-verdict, .step span, .step b, .section-title
{ font-family: 'Noto Nastaliq Urdu', 'Plus Jakarta Sans', serif; line-height: 2; }</style>"""

VERDICT_STYLE = {
    "avoid": ("#fef3f2", "#b42318", "⛔", {"en": "Avoid this product", "ur": "اس پروڈکٹ سے پرہیز کریں"}),
    "caution": ("#fffaeb", "#b54708", "⚠️", {"en": "Caution — check before buying", "ur": "احتیاط — خریدنے سے پہلے تصدیق کریں"}),
    "likely_ok": ("#ecfdf3", "#067647", "✅", {"en": "Likely halal", "ur": "غالباً حلال"}),
    "unknown": ("#f2f4f7", "#475467", "❔", {"en": "Could not decide", "ur": "فیصلہ نہیں ہو سکا"}),
}


def t(key: str) -> str:
    return TEXT[st.session_state.lang].get(key, TEXT["en"].get(key, key))


def card(label, value, sub, color="#101828"):
    st.markdown(f'<div class="hl-card" style="--c:{color}"><div class="lbl">{label}</div><div class="val">{value}</div><div class="sub">{sub}</div></div>', unsafe_allow_html=True)


def badge(status: str) -> str:
    return f'<span class="hl-badge" style="background:{STATUS_COLOR[status]}">{STATUS_LABEL[status][st.session_state.lang]}</span>'


def report_text(r: Result) -> str:
    lines = [f"Halal Lens report — {r.checked_at}", f"Product: {r.product}", f"Source: {r.source} {('(' + r.provider + ')') if r.provider else ''}",
             f"VERDICT: {r.verdict.upper()}", ""] + [f"- {x}" for x in r.reasons] + ["", "Ingredients:", r.ingredients_text, "", "Evidence:"]
    for h in r.hits:
        lines.append(f"- {h.text} -> {h.matched} [{h.status}] ({h.how}) {h.note}")
    if r.unknown:
        lines.append("Not in reference list: " + ", ".join(r.unknown))
    lines += ["", f"Halal logo: {r.logo_text or 'none detected'} (not verified against a registry)",
              f"Expiry: {r.expiry_text or 'not given'} -> {r.expiry_status}", "", "First-pass information only; not a religious ruling."]
    return "\n".join(lines)


def show_result(r: Result):
    home_button("result_top")
    lang = st.session_state.lang
    bg, fg, icon, title = VERDICT_STYLE[r.verdict]
    reasons_html = "".join(f"<div>• {x}</div>" for x in r.reasons)
    st.markdown(f'<div class="hl-verdict" style="background:{bg}; color:{fg}; border-color:{fg}33"><div class="icon">{icon}</div>'
                f'<div><div class="product">{r.product}</div><h2>{title[lang]}</h2>{reasons_html}</div></div>', unsafe_allow_html=True)
    for w in r.warnings:
        st.caption("ℹ️ " + w)

    st.subheader(t("evidence"))
    c1, c2, c3 = st.columns(3)
    counts = {s: sum(1 for h in r.hits if h.status == s) for s in ("haram", "doubtful", "ok")}
    with c1:
        if counts["haram"]:
            card(t("ingredients"), f"{counts['haram']} haram", ", ".join(h.text for h in r.hits if h.status == "haram"), STATUS_COLOR["haram"])
        elif counts["doubtful"]:
            card(t("ingredients"), f"{counts['doubtful']} doubtful", ", ".join(h.text for h in r.hits if h.status == "doubtful"), STATUS_COLOR["doubtful"])
        elif r.hits:
            card(t("ingredients"), "No issues", f"{counts['ok']} checked OK · {len(r.unknown)} unlisted", STATUS_COLOR["ok"])
        else:
            card(t("ingredients"), "Not read", "No ingredients found", STATUS_COLOR["unknown"])
    with c2:
        if r.certifier:
            region = CERTIFIERS.get(r.certifier, "")
            card(t("certification"), f"Logo seen: {r.certifier}", f"{region} · seen on photo, not verified online", STATUS_COLOR["ok"])
        else:
            card(t("certification"), "Missing", "No halal logo detected", STATUS_COLOR["doubtful"])
        if r.market and r.market in MARKET_AUTHORITIES:
            st.caption(f"In {r.market}, look for: {MARKET_AUTHORITIES[r.market]}")
    with c3:
        es = r.expiry_status
        if es == "expired":
            card(t("expiry"), "Expired", f"{r.expiry_date} (label: {r.expiry_text})", STATUS_COLOR["haram"])
        elif es == "soon":
            card(t("expiry"), "Expires soon", r.expiry_date, STATUS_COLOR["doubtful"])
        elif es == "valid":
            card(t("expiry"), "Valid", f"Until {r.expiry_date}", STATUS_COLOR["ok"])
        elif es == "unreadable":
            card(t("expiry"), "Not readable", f"Label says: “{r.expiry_text}” — check the printed date", STATUS_COLOR["unknown"])
        else:
            card(t("expiry"), "Not found", "No expiry date read — check the pack", STATUS_COLOR["unknown"])

    if r.provider:
        st.caption(f"{t('provider_used')}: {r.provider}")

    with st.expander(t("ing_detail"), expanded=r.verdict in ("avoid", "caution")):
        order = {"haram": 0, "doubtful": 1, "ok": 2}
        for h in sorted(r.hits, key=lambda h: order[h.status]):
            st.markdown(f'<div class="hl-row">{badge(h.status)} &nbsp;<b>{h.text}</b> → <i>{h.matched}</i> '
                        f'<span class="hl-muted">({h.how})</span><br><span class="hl-muted">{h.note}</span></div>', unsafe_allow_html=True)
        if r.unknown:
            st.markdown(f"**{t('unknown_items')}:** " + ", ".join(r.unknown))
        st.caption("Starter reference data — not reviewed by a qualified scholar or certifier.")

    with st.expander(t("read_text")):
        st.text(r.ingredients_text or "—")
        if r.logo_text:
            st.text(f"Logo text: {r.logo_text}")

    col_a, col_b = st.columns(2)
    with col_a:
        st.download_button(t("download"), report_text(r), file_name=f"halal_lens_{r.checked_at.replace(' ', '_').replace(':', '')}.txt", width="stretch")
    with col_b:
        st.button(t("new_scan"), width="stretch", on_click=go_home)
    st.info(t("disclaimer"))


def save_result(r: Result):
    st.session_state.result = r
    st.session_state.history.insert(0, r)
    st.session_state.history = st.session_state.history[:50]


# ---------------------------------------------------------------------------
# 10. App
# ---------------------------------------------------------------------------
def tab_labels() -> list[str]:
    return ["📷 " + t("tab_scan"), "🔢 " + t("tab_lookup"), "🕘 " + t("tab_history"), "ℹ️ " + t("tab_about")]


def go_home():
    """Home: result saaf karo aur pehla tab (Check a product) kholo."""
    st.session_state.result = None
    st.session_state["main_tabs"] = tab_labels()[0]


def home_button(where: str):
    st.button("🏠 " + t("home"), key=f"home_{where}", on_click=go_home)


def init_state():
    defaults = {"lang": "en", "result": None, "history": [], "session_keys": {}}
    for k, v in defaults.items():
        st.session_state.setdefault(k, v)


def sidebar():
    with st.sidebar:
        st.markdown(f'<div class="side-brand">{logo_img(44, "logo")}<div><b>Halal Lens</b><br>'
                    '<span class="hl-muted">Halal food label checker</span></div></div>', unsafe_allow_html=True)
        home_button("sidebar")
        st.divider()
        lang_choice = st.radio("🌐 " + t("language"), ["English", "اردو"], horizontal=True, index=0 if st.session_state.lang == "en" else 1)
        new_lang = "en" if lang_choice == "English" else "ur"
        if new_lang != st.session_state.lang:
            st.session_state.lang = new_lang
            st.session_state.pop("main_tabs", None)  # tab ke naam zubaan ke saath badalte hain

        st.markdown("##### 🤖 AI model · Groq (free)")
        key = get_secret("GROQ_API_KEY") or st.session_state.session_keys.get("Groq", "")
        if not get_secret("GROQ_API_KEY"):
            typed = st.text_input(t("enter_key"), type="password", key="key_groq", placeholder="gsk_...")
            if typed:
                st.session_state.session_keys["Groq"] = typed.strip()
                key = typed.strip()
            st.caption("Free key: [console.groq.com/keys](https://console.groq.com/keys)")
        st.caption(f"Groq: {'🟢 ' + t('key_ok') if key else '🔴 ' + t('key_missing')}")

        available = groq_available_models(hashlib.sha256(key.encode()).hexdigest()[:12], key) if key else None
        by_id = {m["id"]: m for m in GROQ_VISION_MODELS}
        options = [m["id"] for m in GROQ_VISION_MODELS] + [CUSTOM_MODEL]

        def fmt(mid):
            if mid == CUSTOM_MODEL:
                return "✏️ Custom model ID…"
            mark = "" if available is None else ("✅ " if mid in available else "⛔ ")
            return mark + by_id[mid]["label"]

        default = 0
        if available:
            default = next((i for i, m in enumerate(GROQ_VISION_MODELS) if m["id"] in available), 0)
        choice = st.selectbox("Vision model", options, index=default, format_func=fmt)
        if choice == CUSTOM_MODEL:
            model = st.text_input("Model ID", placeholder="provider/model-name").strip()
            max_images = 3
        else:
            model, max_images = choice, by_id[choice]["max_images"]
        if available is not None and model and model not in available:
            st.warning("Ye model aap ki key par available nahi. ✅ wala model chunein.")
        elif key and available is None:
            st.caption("Live model list check nahi ho saki.")
        st.divider()
        st.caption(f"Halal Lens v{APP_VERSION} · ingredients checked by local rules, not AI")
    return key, model, max_images


def scan_tab(key, model, max_images):
    if st.session_state.result:
        show_result(st.session_state.result)
        return

    left, right = st.columns([3, 2], gap="large")
    with left:
        methods = {t("m_camera"): "camera", t("m_upload"): "upload", t("m_text"): "text", t("m_barcode"): "barcode"}
        choice = st.segmented_control(t("input_method"), list(methods), default=t("m_upload"))
        method = methods.get(choice, "upload")
        market = st.selectbox(t("market"), ["—"] + list(MARKET_AUTHORITIES), index=0)
        market = "" if market == "—" else market

        if method in ("camera", "upload"):
            if method == "camera":
                shot = st.camera_input(t("take_photo"))
                files = [shot] if shot else []
            else:
                files = st.file_uploader(t("upload_photo"), type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True) or []
            if files:
                if len(files) > max_images:
                    st.info(f"Is model ke saath pehli {max_images} photos parhi jayengi.")
                    files = files[:max_images]
                previews = st.columns(len(files))
                b64s = []
                for i, f in enumerate(files):
                    b64, img = prepare_image(f)
                    b64s.append(b64)
                    previews[i].image(img, width="stretch")
                if not key:
                    st.warning(t("no_key"))
                if st.button("🔍 " + t("analyze"), type="primary", disabled=not (key and model), width="stretch"):
                    with st.spinner(t("reading")):
                        try:
                            key_hash = hashlib.sha256(key.encode()).hexdigest()[:12]
                            data = read_label_cached(tuple(b64s), model, key_hash, key)
                        except Exception as e:
                            st.error(friendly_error(e))
                            return
                    warnings = []
                    if data.get("readable") is False:
                        warnings.append("The AI said the photo is hard to read. " + (data.get("notes") or ""))
                    elif data.get("notes"):
                        warnings.append(str(data["notes"]))
                    logo = data.get("halal_logo_text") or ("HALAL" if data.get("halal_logo_present") else "")
                    r = build_result(data.get("ingredients_text") or "", logo, data.get("expiry_text") or "",
                                     data.get("product_name") or "", method, f"Groq · {model}", market, warnings)
                    save_result(r)
                    st.rerun()

        elif method == "text":
            txt = st.text_area(t("paste_label"), height=140, placeholder=t("paste_ph"))
            c1, c2 = st.columns(2)
            logo = c1.text_input(t("logo_opt"), placeholder="JAKIM, PHA, HALAL…")
            exp = c2.text_input(t("expiry_opt"), placeholder="31/12/2026")
            name = st.text_input("Product name (optional)")
            if st.button("🔍 " + t("analyze"), type="primary", disabled=not txt.strip(), width="stretch"):
                save_result(build_result(txt, logo, exp, name, "text", "", market))
                st.rerun()

        else:  # barcode
            code = st.text_input(t("barcode"), placeholder="e.g. 8961014000000")
            exp = st.text_input(t("expiry_opt"), placeholder="31/12/2026")
            if st.button("🔍 " + t("analyze"), type="primary", disabled=not code.strip(), width="stretch"):
                with st.spinner("Open Food Facts…"):
                    p = lookup_barcode(code)
                if not p or not (p.get("ingredients_text_en") or p.get("ingredients_text")):
                    st.error(t("not_found_off"))
                    return
                labels = " ".join(p.get("labels_tags", []) or []) + " " + (p.get("labels") or "")
                logo = "HALAL (Open Food Facts label)" if "halal" in labels.lower() else ""
                name = " — ".join(x for x in [p.get("brands"), p.get("product_name")] if x)
                r = build_result(p.get("ingredients_text_en") or p.get("ingredients_text"), logo, exp, name, "barcode",
                                 "Open Food Facts", market, [t("off_source")])
                save_result(r)
                st.rerun()

    with right:
        st.markdown("#### " + t("samples"))
        for name, s in SAMPLES.items():
            with st.container(border=True):
                st.markdown(f'<div class="sample-top" style="background:{s["color"]}">{name}<small>Demo · fictional product</small></div>'
                            f'<div class="sample-ing">{s["ingredients"]}</div>', unsafe_allow_html=True)
                if st.button("▶ " + t("analyze"), key=f"sample_{name}", width="stretch"):
                    save_result(build_result(s["ingredients"], s["logo"], s["expiry"], name, "sample", "", "", ["Demo sample — fictional product."]))
                    st.rerun()


def lookup_tab():
    home_button("lookup_tab")
    q = st.text_input(t("lookup_ph"), label_visibility="collapsed", placeholder=t("lookup_ph"))
    if q.strip():
        results = []
        if re.fullmatch(r"\s*(e|ins)?\s?-?\d{3,4}[a-f]?\s*", q, re.I):
            e = lookup_e_number(re.sub(r"(?i)ins", "", q).strip())
            if e:
                results.append(e)
        ql = q.lower().strip()
        for e in INGREDIENT_DB:
            if e not in results and (ql in e["name"].lower() or any(ql in a for a in e["aliases"])):
                results.append(e)
        if not results:
            st.warning("Not in the reference list. That does not mean it is haram — check with a certifier.")
        for e in results[:12]:
            st.markdown(f'<div class="hl-row">{badge(e["status"])} &nbsp;<b>{e["name"]}</b> '
                        f'<span class="hl-muted">{e["e"] or ""}</span><br>{e["note"]}<br>'
                        f'<span class="hl-muted">Also called: {", ".join(e["aliases"][:8])}</span></div>', unsafe_allow_html=True)
    with st.expander("Full reference list"):
        rows = [{"Name": e["name"], "E-number": e["e"] or "", "Status": STATUS_LABEL[e["status"]]["en"], "Note": e["note"]} for e in INGREDIENT_DB]
        st.dataframe(rows, width="stretch", hide_index=True)


def history_tab():
    home_button("history_tab")
    hist = st.session_state.history
    if not hist:
        st.info(t("history_empty"))
        return
    rows = [{"Time": r.checked_at, "Product": r.product, "Verdict": r.verdict, "Source": r.source,
             "Haram": ", ".join(h.text for h in r.hits if h.status == "haram"),
             "Doubtful": ", ".join(h.text for h in r.hits if h.status == "doubtful"),
             "Logo": r.certifier, "Expiry": r.expiry_status} for r in hist]
    st.dataframe(rows, width="stretch", hide_index=True)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    c1, c2 = st.columns(2)
    c1.download_button(t("dl_history"), buf.getvalue(), "halal_lens_history.csv", "text/csv", width="stretch")
    if c2.button(t("clear_history"), width="stretch"):
        st.session_state.history = []
        st.rerun()
    st.download_button("JSON", json.dumps([asdict(r) for r in hist], default=str, indent=2), "halal_lens_history.json", "application/json")


def about_tab():
    home_button("about_tab")
    st.markdown(f"""
**Halal Lens v{APP_VERSION}**

1. **AI reads, rules decide.** The AI only copies text from the photo. Every halal/haram flag comes from the reference list, so you can see *why*.
2. **Three separate signals:** ingredients, halal logo, expiry date. A logo is only *seen* on the photo — it is not checked against a live certifier registry.
3. **Plant source wins:** “emulsifier (E471, vegetable)” is marked OK; “E471” alone is doubtful.
4. **Barcode** data comes from Open Food Facts (community data).
5. **Privacy:** photos are sent only to Groq for reading; nothing is stored on a server by this app. History lives in your browser session only.

{t('disclaimer')}
""")


def html(s: str) -> None:
    """HTML ko markdown se bachata hai: har line ki shuru ki jagah aur khaali lines hata deta hai.
    (Markdown mein khaali line ke baad indented line 'code block' ban jati hai.)"""
    st.markdown("\n".join(l.strip() for l in s.splitlines() if l.strip()), unsafe_allow_html=True)


def hero(compact: bool):
    lang = st.session_state.lang
    n_ing = len(INGREDIENT_DB)
    n_alias = sum(len(e["aliases"]) for e in INGREDIENT_DB)
    n_e = len(E_INDEX) + len(E_FAMILY)
    if compact:
        html(f'''<div class="hero compact"><div class="hero-text"><h1>{logo_img(42, "hero-logo")} Halal <span class="gold">Lens</span></h1>
            <p class="hero-sub" style="margin:0">{t("hero_sub_short")}</p></div></div>''')
        return
    ur_line = "" if lang == "ur" else f'<p class="hero-ur">{TEXT["ur"]["hero_sub"]}</p>'
    sub_cls = "hero-ur" if lang == "ur" else "hero-sub"
    html(f'''
<div class="hero">
  <div class="hero-text">
    <div class="hero-brand">{logo_img(46, "hero-logo")}<span class="hero-badge">{t("hero_badge")}</span></div>
    <h1>{t("hero_title")}<br><span class="gold">{t("hero_title2")}</span></h1>
    <p class="{sub_cls}">{t("hero_sub")}</p>
    {ur_line}
    <div class="chips"><span>📷 {t("chip1")}</span><span>🔢 {t("chip2")}</span><span>✅ {t("chip3")}</span><span>📅 {t("chip4")}</span></div>
    <div class="stats">
      <div><b>{n_alias}+</b><span>{t("stat1")}</span></div>
      <div><b>{n_e}+</b><span>{t("stat2")}</span></div>
      <div><b>{len(CERTIFIERS) - 1}</b><span>{t("stat3")}</span></div>
    </div>
  </div>
  <div class="hero-art">
    <div class="mock">
      <div class="top">Fruity Gummy</div>
      <div class="ing">INGREDIENTS</div>
      <div class="line"></div><div class="line bad"></div><div class="line"></div><div class="line warn"></div><div class="line" style="width:80%"></div>
      <div class="seal">HALAL?</div>
      <div class="scan"></div>
    </div>
    <div class="lens">🔍</div>
  </div>
</div>''')


def how_it_works():
    html(f'''<div class="section-title">{t("how_title")}</div>
<div class="steps">
  <div class="step"><div class="num">1</div><b>{t("s1")}</b><span>{t("s1d")}</span></div>
  <div class="step"><div class="num">2</div><b>{t("s2")}</b><span>{t("s2d")}</span></div>
  <div class="step"><div class="num">3</div><b>{t("s3")}</b><span>{t("s3d")}</span></div>
</div>''')


def main():
    init_state()
    st.markdown(CSS, unsafe_allow_html=True)
    key, model, max_images = sidebar()
    if st.session_state.lang == "ur":
        st.markdown(URDU_CSS, unsafe_allow_html=True)
    has_result = st.session_state.result is not None
    hero(compact=has_result)
    if not has_result:
        how_it_works()
    tabs = st.tabs(tab_labels(), key="main_tabs", on_change="rerun")
    with tabs[0]:
        scan_tab(key, model, max_images)
    with tabs[1]:
        lookup_tab()
    with tabs[2]:
        history_tab()
    with tabs[3]:
        about_tab()
    st.markdown(f'<div class="app-footer">{logo_img(22, "foot-logo")} <b>Halal Lens</b> — {t("footer")}<br>{t("disclaimer")}</div>', unsafe_allow_html=True)


if __name__ == "__main__":
    main()
