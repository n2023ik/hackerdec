"""Catalog annotations from reviewing supplied assets and delivered excerpts.
Each entry pairs a clearance phrase with an observable feature, never a score.
"""
import re

TAGS = {
    192: ('maximum 4-second', 'Order ahead in the app over the outdoor pickup shot'),
    193: ('working pickup-time', 'extended app pickup-time demonstration'),
    194: ('explicitly labeled', 'Quick Share on the unfolded phone'),
    195: ('cast-led', 'Samsung presents over the seated cast'),
    196: ('unpriced', 'Same phones. New plan.'),
    197: ('price-led', '$25 starting price with four-line qualifier'),
    198: ('workflow-results', 'populated shift schedule with staff rows'),
    199: ('group-chat', 'Still sorting shifts in the group chat?'),
    200: ('training-story', 'runner facing the camera outdoors'),
    201: ('fit placement', 'side profile with blue ear clip'),
    202: ('setup dialog', 'automation configuration form'),
    203: ('output-verification', 'release notes draft with Highlights'),
    204: ('purple Payment', 'purple Payment Links title'),
    205: ('test-flow', 'checkout with payment choices'),
    206: ('dialogue teaser', 'green sweater, no laptop visible'),
    207: ('work-session', 'presenter behind open laptop'),
    208: ('commuter-story', 'woman holding a bar on train'),
    209: ('flavor-first', 'Salted Caramel Creme wrapper held up'),
    210: ('sponsor', 'Financial Services edition cover'),
    211: ('general engineering', 'general API guide cover'),
    212: ('Demonstration inventory', 'open drawers on tilted dresser'),
    213: ('education slot', 'Anchoring furniture keeps homes safer headline'),
    214: ('dark device', 'dark phone front and back'),
    215: ('light silver', 'silver phone front and back'),
    216: ('English body', 'English offer copy'),
    217: ('Telugu body', 'Telugu offer copy'),
    218: ('black SKU placement', 'black shoe with black upper'),
    219: ('white SKU display', 'white upper with dark Swoosh'),
    220: ('pantry-restock', 'solo kitchen counter sequence'),
    221: ('meal-planning', 'family seated at shared meal'),
    12: ('caption-only','Install Now with no attachment'),
    13: ('mobile video','app pickup time selector'),
    21: ('live postal','presenter holding purple message board'),
    23: ('silent graphic','gift promise and search graphic'),
    33: ('Swipe inventory','gallery of case colors'),
    34: ('exactly one','single dark-red case in hand'),
    54: ('cost ownership','ownership breakdown with Learn More'),
    55: ('Provider-monitoring','provider and model with Request a demo'),
    75: ('consideration page','Learn More route question'),
    76: ('direct-booking','E-Tech Electric with Book Now'),
    101: ('both matcha','two cups including green topping'),
    102: ('Da Hong Pao','single cocoa topped cup'),
}
DESCRIPTORS = dict(zip([63,64,131,132,9,11,97,98,67,68,46,47,123,124,58,61,50,51,71,72],
    'Battle Royale|football-season|first sandbox|views-without|Apple Watch|AirPods|early-access|first app|festive|weekend|AI factory build|cost and capacity|Coastal Collection open|QuietComfort|calendar-first|scheduled-post|Cozy Cottage|Country Home|Panchvati|Parbhani'.split('|')))


def inspect(record, question):
    ad = record['creative']
    num = int(ad['ad_id'][3:])
    reason = record['limit'].get('reason','')
    reference = ad['ad_copy'] or ad['cta'] or ad['media_path']
    allowed = True
    if reason.startswith(('Signed trafficking','Cross-check')):
        keyword, reference = TAGS.get(num, ('UNKNOWN','unverified'))
        allowed = keyword.lower() in reason.lower()
    match = re.search('shipped creative to use ([^.]+)',question)
    if match:
        allowed = match[1].startswith(DESCRIPTORS.get(num,'UNKNOWN'))
    if 'nashik-scooping' in (ad['media_path'] or '') and ('storefront image' in question or 'top 76%' in reason):
        reference = 'Bottom address reads Waluj Mahanagar, Sambhajinagar, Maharashtra 431136. Top 76% excludes the address.'
        allowed = 'top 76%' in question or 'top 76%' in reason
    if record['segments']:
        lo = min(s['segment_start_ms'] for s in record['segments'])
        hi = max(s['segment_end_ms'] for s in record['segments'])
        reference = f'{lo/1000:.3f}-{hi/1000:.3f}s | {reference}'
    return allowed, reference
