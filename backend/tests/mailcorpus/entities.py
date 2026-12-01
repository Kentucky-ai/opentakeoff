"""Fictional entities for the job-mail corpus: general contractors, people, places, projects.

Every company and person here is invented. Domains use the reserved ``.test`` top-level domain so no generated address
can belong to anyone. Pools are split three ways (train / dev / test) so the held-out set names companies, people,
cities and projects the tuned code never saw.
"""
from __future__ import annotations

GC_WORDS = [
    "Ashgrove", "Bellwether", "Cobalt Ridge", "Dunmore", "Everline", "Foxhollow", "Granitebay", "Harrowgate", "Ironleaf",
    "Juniper Creek", "Kestrel", "Larkspur", "Millbrook", "Northvale", "Oakhurst", "Pinecrest", "Quarrystone", "Redfern",
    "Stonebridge", "Thornbury", "Umberfield", "Valecrest", "Westmarch", "Yarrowby", "Zephyrine", "Alderbank", "Briarwood",
    "Copperline", "Deepwell", "Eastholm", "Fernway", "Glenmoor", "Hollister Vale", "Inkberry", "Jasperton", "Kingsmere",
    "Lindenfall", "Marrowdale", "Nettlefield", "Orchardine", "Pembrook", "Quillfeather", "Rookwood", "Saltmarsh",
    "Tamarind", "Underhill", "Vantmoor", "Wrenfield", "Yellowpine", "Zinnfield", "Amberlane", "Blackthorn", "Cindervale",
    "Dovecote", "Emberline", "Flintridge", "Goldmere", "Heathcote", "Ivorystone", "Jadewater",
]
GC_SUFFIX = ["Construction", "Builders", "Contracting", "General Contractors", "Construction Co.", "Building Group",
             "Constructors", "Construction Services", "Builders, Inc.", "Contractors LLC"]

FIRST = ["Dana", "Morgan", "Riley", "Jordan", "Casey", "Avery", "Quinn", "Reese", "Skyler", "Rowan", "Emerson", "Hayden",
         "Parker", "Sawyer", "Blake", "Cameron", "Drew", "Elliot", "Finley", "Harper", "Jamie", "Kendall", "Logan",
         "Marlowe", "Noel", "Oakley", "Peyton", "Remy", "Sasha", "Tatum", "Val", "Wren", "Arden", "Bellamy", "Corin",
         "Darcy", "Ember", "Frankie", "Greer", "Hollis", "Indy", "Jules", "Kit", "Lane", "Milan", "Nico"]
LAST = ["Whitfield", "Ashby", "Brennick", "Calloway", "Dorrance", "Ellery", "Fairbanks", "Galloway", "Hartigan",
        "Ingram", "Jessup", "Kittredge", "Lockhart", "Merriweather", "Northcott", "Oyelaran", "Pennington", "Quarles",
        "Rasmussen", "Sorensen", "Thackeray", "Underwood", "Vasquez-Lyle", "Wexley", "Yardley", "Zamora-Finch",
        "Abernathy", "Blackwood", "Castellanos", "Delacroix-Hale", "Esterhaus", "Fenwick", "Grimsby", "Holloway",
        "Isherwood", "Jankowski", "Kowalczyk", "Lindqvist", "Moravec", "Nakashima", "Okonkwo", "Petrakis"]

# (city, state, IANA zone): real places only for time zones and addresses; no real building or company is named.
CITIES = [
    ("Louisville", "KY", "America/Kentucky/Louisville"), ("Lexington", "KY", "America/New_York"),
    ("Nashville", "TN", "America/Chicago"), ("Knoxville", "TN", "America/New_York"),
    ("Columbus", "OH", "America/New_York"), ("Indianapolis", "IN", "America/Indiana/Indianapolis"),
    ("Chicago", "IL", "America/Chicago"), ("Denver", "CO", "America/Denver"), ("Phoenix", "AZ", "America/Phoenix"),
    ("Boise", "ID", "America/Boise"), ("Portland", "OR", "America/Los_Angeles"), ("Sacramento", "CA", "America/Los_Angeles"),
    ("Austin", "TX", "America/Chicago"), ("El Paso", "TX", "America/Denver"), ("Atlanta", "GA", "America/New_York"),
    ("Raleigh", "NC", "America/New_York"), ("Omaha", "NE", "America/Chicago"), ("Salt Lake City", "UT", "America/Denver"),
    ("Albuquerque", "NM", "America/Denver"), ("Tampa", "FL", "America/New_York"), ("Pensacola", "FL", "America/Chicago"),
    ("Detroit", "MI", "America/Detroit"), ("Milwaukee", "WI", "America/Chicago"), ("Kansas City", "MO", "America/Chicago"),
    ("Spokane", "WA", "America/Los_Angeles"), ("Las Vegas", "NV", "America/Los_Angeles"),
    ("Anchorage", "AK", "America/Anchorage"), ("Honolulu", "HI", "Pacific/Honolulu"), ("Richmond", "VA", "America/New_York"),
    ("Birmingham", "AL", "America/Chicago"), ("Tulsa", "OK", "America/Chicago"), ("Charleston", "WV", "America/New_York"),
]

STREETS = ["Maple", "Industrial", "Commerce", "Riverside", "Harbor", "Lakeview", "Founders", "Quarry", "Mill", "Orchard",
           "Canal", "Granite", "Beacon", "Station", "Willow", "Summit", "Prairie", "Cedar", "Union", "Foundry", "Depot",
           "Meadow", "Ridge", "Bluff", "Garnet", "Lantern", "Pioneer", "Signal", "Tanner", "Vista"]
STREET_KIND = ["St", "Ave", "Blvd", "Rd", "Dr", "Pkwy", "Way", "Ln"]

PLACE = ["Riverside", "Harbor View", "Oak Park", "Cedar Hills", "Maple Grove", "Pine Ridge", "Lakeshore", "Westfield",
         "Eastgate", "Northpoint", "Southbend Commons", "Willow Creek", "Stonegate", "Fox Run", "Mill Pond", "Briar Glen",
         "Copper Canyon", "Silver Lake", "Granite Falls", "Heritage Square", "Founders Park", "Clearwater",
         "Ironwood", "Elm Terrace", "Sunset Ridge", "Bluebonnet", "Quail Hollow", "Red Oak", "Aspen Meadows", "Tidewater",
         "Kingsbridge", "Hawthorne", "Lantern Bay", "Prairie Wind", "Meadowlark", "Thistle Bend"]
BUILDING = ["Elementary School Addition", "Middle School Renovation", "High School Gymnasium", "Medical Office Building",
            "Public Library Renovation", "Fire Station No. {n}", "Police Substation", "Community Center",
            "Senior Living Phase {n}", "Apartments Building {n}", "Distribution Center", "Water Treatment Plant Upgrades",
            "Tenant Improvement Suite {n}00", "Dental Clinic Fit-Out", "Credit Union Branch", "Parking Structure",
            "Recreation Center Pool Enclosure", "Animal Shelter", "Transit Center", "Science Building Renovation",
            "Courthouse Annex", "Hotel Renovation", "Veterans Clinic", "Early Learning Center", "Church Fellowship Hall",
            "Maintenance Facility", "Student Housing", "Brewery Taproom Build-Out", "Urgent Care", "Retail Shell Building"]
OWNERS = ["County", "City", "School District", "Housing Authority", "Parks Department", "Water District",
          "Community College", "Port Authority"]
TRADES = ["Division 09 - Finishes", "Flooring", "Drywall & Acoustical Ceilings", "Painting", "Concrete", "Masonry",
          "Electrical", "Plumbing", "HVAC", "Roofing", "Doors, Frames & Hardware", "Glazing & Storefront",
          "Casework", "Earthwork & Site Utilities", "Fire Protection", "Structural Steel", "Tile", "Signage"]

SUB_COMPANY = "Bluegrass Floor & Wall"            # the workspace's own company (a fictional flooring sub)
SUB_DOMAIN = "bluegrassfloor.test"
OWN_ADDRESS = "estimating@bluegrassfloor.test"
OWN_PEOPLE = [("Terry Ballard", "terry@bluegrassfloor.test"), ("Lou Ferris", "lou@bluegrassfloor.test")]


def split_pool(items: list, split: str) -> list:
    """Disjoint thirds-ish of a pool: train gets 60 %, dev 20 %, test the last 20 %."""
    n = len(items)
    a, b = int(n * 0.6), int(n * 0.8)
    return {"train": items[:a], "dev": items[a:b], "test": items[b:]}[split]


def slug(s: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "", s.lower())
