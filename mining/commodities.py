"""The game's trade goods, said the way a pilot says them ("narcotics", "battle weapons") and the name the price service wants.

mining/minerals.py already knows the minable ones. This list is for everything else you can buy and sell, so "find me narcotics" and
"where can I buy battle weapons" can be looked up. The price service (Ardent) wants the game's own short name: narcotics is
"basicnarcotics", slaves are "imperialslaves"."""
import re

# spoken words -> (name the price service uses, how she says it)
_GOODS = {
    "narcotics": ("basicnarcotics", "Narcotics"), "basic narcotics": ("basicnarcotics", "Narcotics"),
    "battle weapons": ("battleweapons", "Battle Weapons"), "battleweapons": ("battleweapons", "Battle Weapons"),
    "personal weapons": ("personalweapons", "Personal Weapons"), "non lethal weapons": ("nonlethalweapons", "Non-Lethal Weapons"),
    "reactive armour": ("reactivearmour", "Reactive Armour"), "reactive armor": ("reactivearmour", "Reactive Armour"),
    "imperial slaves": ("imperialslaves", "Imperial Slaves"), "slaves": ("slaves", "Slaves"), "slavery": ("slaves", "Slaves"),
    "tobacco": ("tobacco", "Tobacco"), "liquor": ("liquor", "Liquor"),
    "performance enhancers": ("performanceenhancers", "Performance Enhancers"), "combat stabilisers": ("combatstabilisers", "Combat Stabilisers"),
    "combat stabilizers": ("combatstabilisers", "Combat Stabilisers"), "progenitor cells": ("progenitorcells", "Progenitor Cells"),
    "agri medicines": ("agriculturalmedicines", "Agri-Medicines"), "agricultural medicines": ("agriculturalmedicines", "Agri-Medicines"),
    "basic medicines": ("basicmedicines", "Basic Medicines"), "domestic appliances": ("domesticappliances", "Domestic Appliances"),
    "consumer technology": ("consumertechnology", "Consumer Technology"), "food cartridges": ("foodcartridges", "Food Cartridges"), "fruit and vegetables": ("fruitandvegetables", "Fruit and Vegetables"), "algae": ("algae", "Algae"), "animal meat": ("animalmeat", "Animal Meat"), "water purifiers": ("waterpurifiers", "Water Purifiers"),
    "hydrogen fuel": ("hydrogenfuel", "Hydrogen Fuel"), "hydrogen peroxide": ("hydrogenperoxide", "Hydrogen Peroxide"),
    "mineral oil": ("mineraloil", "Mineral Oil"), "explosives": ("explosives", "Explosives"), "fertiliser": ("agronomictreatment", "Agronomic Treatment"),
    "agronomic treatment": ("agronomictreatment", "Agronomic Treatment"), "pesticides": ("pesticides", "Pesticides"),
    "polymers": ("polymers", "Polymers"), "semiconductors": ("semiconductors", "Semiconductors"), "superconductors": ("superconductors", "Superconductors"), "titanium": ("titanium", "Titanium"), "aluminium": ("aluminium", "Aluminium"),
    "ceramic composites": ("ceramiccomposites", "Ceramic Composites"), "insulating membrane": ("insulatingmembrane", "Insulating Membrane"),
    "microbial furnaces": ("heliostaticfurnaces", "Microbial Furnaces"), "computer components": ("computercomponents", "Computer Components"), "power generators": ("powergenerators", "Power Generators"), "thermal cooling units": ("coolinghoses", "Micro-Weave Cooling Hoses"),
    "survival equipment": ("survivalequipment", "Survival Equipment"), "atmospheric processors": ("atmosphericextractors", "Atmospheric Processors"),
    "building fabricators": ("buildingfabricators", "Building Fabricators"), "crop harvesters": ("cropharvesters", "Crop Harvesters"),
    "marine equipment": ("marineequipment", "Marine Equipment"), "mineral extractors": ("mineralextractors", "Mineral Extractors"),
    "land enrichment systems": ("landenrichmentsystems", "Land Enrichment Systems"), "geological equipment": ("geologicalequipment", "Geological Equipment"), "biowaste": ("biowaste", "Biowaste"), "toxic waste": ("toxicwaste", "Toxic Waste"), "chemical waste": ("chemicalwaste", "Chemical Waste"),
    "military grade fabrics": ("militarygradefabrics", "Military Grade Fabrics"), "synthetic fabrics": ("syntheticfabrics", "Synthetic Fabrics"),
    "natural fabrics": ("naturalfabrics", "Natural Fabrics"),
    "luxury cargo": ("lucuryloot", "Luxury Cargo"), "gold": ("gold", "Gold"), "silver": ("silver", "Silver"), "palladium": ("palladium", "Palladium"),
    "tritium": ("tritium", "Tritium"), "liquid oxygen": ("liquidoxygen", "Liquid Oxygen"), "bromellite": ("bromellite", "Bromellite"),
    "indite": ("indite", "Indite"), "gallite": ("gallite", "Gallite"), "coltan": ("coltan", "Coltan"), "uraninite": ("uraninite", "Uraninite"),
    "lepidolite": ("lepidolite", "Lepidolite"), "cobalt": ("cobalt", "Cobalt"), "rhodplumsite": ("rhodplumsite", "Rhodplumsite"),
    "painite": ("painite", "Painite"), "low temperature diamonds": ("lowtemperaturediamonds", "Low Temperature Diamonds"),
    "void opals": ("opal", "Void Opals"), "alexandrite": ("alexandrite", "Alexandrite"), "monazite": ("monazite", "Monazite"),
    "musgravite": ("musgravite", "Musgravite"), "serendibite": ("serendibite", "Serendibite"), "benitoite": ("benitoite", "Benitoite"),
    "grandidierite": ("grandidierite", "Grandidierite"), "bauxite": ("bauxite", "Bauxite"), "platinum": ("platinum", "Platinum"),
    "osmium": ("osmium", "Osmium"), "praseodymium": ("praseodymium", "Praseodymium"), "samarium": ("samarium", "Samarium"),
    "thorium": ("thorium", "Thorium"), "bertrandite": ("bertrandite", "Bertrandite"), "pyrophyllite": ("pyrophyllite", "Pyrophyllite"),
    "gold ore": ("gold", "Gold"),
}
_ALIASES = sorted(_GOODS, key=len, reverse=True)           # longest first: "imperial slaves" before "slaves"


def _tidy(text):
    return " " + re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", str(text or "").lower())) + " "


def from_speech(text):
    """'find me battle weapons' -> ('battleweapons', 'Battle Weapons'), or None."""
    tidy = _tidy(text)
    for alias in _ALIASES:
        if " " + alias + " " in tidy:
            return _GOODS[alias]
    return None


def spoken(symbol):
    for known, label in _GOODS.values():
        if known == symbol:
            return label
    return None
