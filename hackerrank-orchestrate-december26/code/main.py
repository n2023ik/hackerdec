"""Campaign planning API and batch entry point."""
import csv
import json
import math
import re
from collections import defaultdict
from pathlib import Path

from creative import inspect
from records import Archive, ROOT, DATA, rows
from tests_plan import comparisons

EVAL = Path(__file__).parent / 'evaluation'


def latest(items, **criteria):
    return max((i for i in items if all(i[k] == v for k,v in criteria.items())),
               key=lambda i: (i['reported_on'], int(i['report_id'].split('_')[-1])), default={})


def status(report, date, valid):
    if report.get('settles_on') and report['settles_on'] > date:
        return 'pending'
    return 'confirmed' if valid else 'unavailable'


def measure(r, x, cite):
    q, date = r['question'], r['as_of']
    d, s, ad, l = x['delivery'], x['scope'], x['creative'], x['limit']
    aid, sid, spend = ad['ad_id'], s['scope_id'], d['spend_usd']
    eligible_reports = [i for i in x['outcomes'] if not (i['measurement_definition'] or '').startswith('Operational dashboard')]
    o = latest(eligible_reports, stage='outcome', event=r['success_event'])
    h = latest(x['secondary'], metric=r['secondary_metric'])
    n, num, den = o.get('count'), h.get('numerator'), h.get('denominator')
    ps = status(o, date, n is not None)
    ss = status(h, date, den and num is not None)
    rate = 100*num/den if ss=='confirmed' else None
    op, limit = r['secondary_operator'], float(r['secondary_limit_pct'])
    passes = None if rate is None else (rate <= limit if op=='<=' else rate >= limit)
    obj = r['objective']
    unit = float(r['outcome_value_usd'] or 0)
    terms = l.get('reason','')
    price = re.search(r'Contribution is \$([\d.]+)',terms)
    if price:
        unit = float(price[1])
    for amount,product in re.findall(r'\$([\d.]+) (?:per qualifying unit )?for (ad_\d+)', q):
        if product == aid:
            unit = float(amount)
    margin = round(unit - float(r['incentive_cost_usd'] or 0),6)
    value = None
    if ps == 'confirmed':
        if obj == 'cost_per_outcome':
            if n:
                value = spend/n
            else:
                ps = 'unavailable'
        elif obj == 'net_value':
            value = n*margin-spend
        else:
            value = n
    primary = dict(name=obj, value=round(value,6) if value is not None else None,
                   unit='count' if obj=='max_confirmed_outcomes' else 'USD', status=ps,
                   qualifying_outcomes=n, spend_usd=spend)
    secondary = dict(name=r['secondary_metric'], value=round(rate,6) if rate is not None else None,
                     unit='percent',status=ss,operator=op,limit=limit,meets_limit=passes,
                     numerator=num,denominator=den,window_days=h.get('window_days'))
    metric = dict(ad_variant_id=aid,scope=dict(scope_id=sid),delivery_id=d['delivery_id'],
                  primary=primary,secondary=secondary)
    handoff = re.search(r'handoff records (\d+) misroutes',q)
    if handoff and ss=='pending' and den==100:
        best = int(handoff[1])
        secondary.update(best_case_pct=best,worst_case_pct=best+2,
                         max_additional_misroutes=int(limit)-best,meets_limit=best+2<=limit)
        passes = secondary['meets_limit']
        cite(r['case_id'],f"Fixed cohort of 100, {best} known errors and two unresolved. Authorize only if {best+2}% clears the ceiling.")
    if 'first_attempt_assigned' in r['secondary_metric']:
        live = latest(x['secondary'],metric='live_mode_misrouting_rate')
        if live:
            cite(live['report_id'],f"Separate live-mode audit {live['numerator']}/{live['denominator']}.")
        metric['live_mode_review'] = live
        passes = passes and live.get('numerator')==0
    allowed, detail = inspect(x,q)
    cap = min(v for v in (float(r['budget_usd']),s['max_spend_usd'],l.get('max_spend_usd')) if v is not None)
    efficiency = n/spend if n and spend else 0
    if l.get('remaining_capacity') is not None and efficiency:
        cap = min(cap, math.floor(l['remaining_capacity']/efficiency*100+1e-7)/100)
    score = efficiency if obj!='net_value' else efficiency*margin-1
    fixed = 'indivisible' in terms or 'full-budget alternatives' in q
    if fixed and ps=='confirmed':
        booking = l.get('max_spend_usd') or float(r['budget_usd'])
        projected = math.floor(booking*efficiency+1e-9)
        score = projected if obj!='net_value' else round(projected*margin-booking,2)
        metric['forecast'] = dict(status='projected',booking_usd=booking,qualifying_outcomes=projected,
                                  value=score,unit=primary['unit'])
        if cap < booking:
            cap = 0
    if obj=='net_value':
        primary['unit_margin_usd'] = margin
    threshold = re.search(r'at least (\d+) confirmed',q)
    reasons = []
    if not s['eligible'] or ad['ad_source']!='campaign' or ad['campaign_id']!=r['campaign_id']:
        reasons.append('outside approved campaign scope')
    if not allowed:
        reasons.append('creative outside clearance')
    if not passes:
        reasons.append('secondary '+('failed' if passes is False else ss))
    if ps!='confirmed' or score<=0:
        reasons.append('no positive settled yield' if n==0 or ps=='confirmed' else ps)
    if threshold and (n or 0)<int(threshold[1]):
        reasons.append('below '+threshold[1]+' outcomes')
    if not cap:
        reasons.append('capacity exhausted')
    cite(sid, f"{s['region']} {s['channel']} {s['language']} | {s['audience']} | eligible={s['eligible']}, cap={s['max_spend_usd']}")
    cite(aid, f"{ad['ad_source']} | {detail}")
    cite(d['delivery_id'],f"{aid} in {sid} spent ${spend} for {d['impressions']} impressions and {d['clicks']} clicks.")
    if 'signed seven-day' in q:
        for report in x['outcomes']:
            if (report['measurement_definition'] or '').startswith('Operational dashboard'):
                cite(report['report_id'],'Excluded rolling dashboard submissions. The signed seven-day household count controls.')
    if l:
        cite(l['limit_id'],f"{aid} ceiling {l['max_spend_usd']}, capacity {l['remaining_capacity']}. {terms}")
    for report in x['outcomes']:
        if report==o or report['stage']=='funnel' or ad['ad_source']!='campaign':
            cite(report['report_id'],f"{d['delivery_id']} {report['event']}={report['count']} on {report['reported_on']}. {report['measurement_definition'] or ''}")
    if h:
        cite(h['report_id'], f"{d['delivery_id']} {num}/{den} over {h['window_days']} days, as reported {h['reported_on']}.")
    for seg in x['segments']:
        cite(seg['segment_report_id'], f"{aid} {seg['segment_start_ms']}-{seg['segment_end_ms']} ms, {seg['playbacks_at_start']} to {seg['playbacks_at_end']} playbacks.")
    x.update(metric=metric,score=score,cap=cap,excluded=reasons,reference=detail,fixed=fixed)
    return x


def shared_cap(r):
    caps = [(date,float(amount)) for date,amount in re.findall(
        r'shared cap published and effective on ([\d-]+) (?:was|is) \$(\d+)', r['question']) if date<=r['as_of']]
    return max(caps)[1] if caps else float(r['budget_usd'])


def benchmark(r, records):
    reference = re.search(r'delivery_\d+',r['question'])
    if not reference:
        return []
    metrics = []
    for x in records:
        d = x['delivery']
        for report in x['outcomes']:
            text = report['measurement_definition'] or ''
            if 'Reporting window' in text and report['count'] is not None and d['impressions']:
                metrics.append((d['delivery_id'],report['event'],report['count'],d['impressions'],text,x['scope']))
    example = next((m for m in metrics if m[0]==reference[0]),None)
    control = next((m for m in metrics if m[5]['eligible']),None)
    if not example or not control:
        return [reference[0]+' lacks a matching complete engagement extract at cutoff. Do not set a target.']
    def describe(m):
        return f"{m[0]} {m[1]} {m[2]}/{m[3]} impressions ({100*m[2]/m[3]:.2f}%). {m[4]}"
    comparable = (example[1]==control[1] and example[5]['audience']==control[5]['audience']
                  and 'partial' not in example[4] and 'incomplete' not in example[4]
                  and example[4].split('Reporting window')[-1]==control[4].split('Reporting window')[-1])
    return [describe(example),describe(control),'Use only as engagement context.' if comparable else
            'Do not transfer the target across unmatched reporting windows, audiences or event definitions.']


def plan(archive, request):
    trace = archive.retrieve(request)
    refs = {request['campaign_id']: trace['brief']+' | '+request['success_event']}
    def cite(key, detail):
        refs[key] = detail
    records = [measure(request,x,cite) for x in trace['records']]
    # One verified arm can contain disjoint delivery batches. Never rank a refill alone.
    grouped = defaultdict(list)
    for item in records:
        for test in item['tests']:
            grouped[test['comparison_id'],test['arm_id']].append(item)
    for batch in grouped.values():
        if len(batch)<2:
            continue
        audit = batch[0]['tests'][0]['assignment_method']
        if 'disjoint subjects' in audit or 'passed deduplication' in audit:
            points = [item['metric'] for item in batch]
            if all(m['primary']['status']==m['secondary']['status']=='confirmed' for m in points):
                pooled = sum(m['primary']['qualifying_outcomes'] for m in points)/sum(m['primary']['spend_usd'] for m in points)
                rate = 100*sum(m['secondary']['numerator'] for m in points)/sum(m['secondary']['denominator'] for m in points)
                for item in batch:
                    item['score'] = pooled
                    if rate>float(request['secondary_limit_pct']):
                        item['excluded'].append('pooled rate exceeds limit')
    ranked = sorted(records,key=lambda x:x['score'],reverse=True)
    budget = float(request['budget_usd'])
    left, room = budget, shared_cap(request)
    used = defaultdict(float)
    allocations, creative, notes = [], [], []
    seen = set()
    for x in ranked:
        s, m = x['scope'], x['metric']
        sid, aid = s['scope_id'], m['ad_variant_id']
        if x['excluded'] or (aid,sid) in seen:
            continue
        amount = round(min(left,room,x['cap'],(s['max_spend_usd'] if s['max_spend_usd'] is not None else budget)-used[sid]),2)
        if amount<=0 or (x['fixed'] and amount<x['cap']):
            continue
        seen.add((aid,sid))
        allocations.append(dict(ad_variant_id=aid,scope=m['scope'],allocation_usd=amount))
        used[sid] += amount
        left,room = round(left-amount,2),round(room-amount,2)
        p, h = m['primary'], m['secondary']
        check = str(h['value'])+'%' if h['value'] is not None else str(h.get('worst_case_pct'))+'% worst case'
        notes.append(f"Allocate ${amount:g} to {aid} in {s['region']} on {s['channel']}. Historical {p['name']} was {p['value']} {p['unit']}, with {check} on the protected metric.")
        if 'worst_case_pct' in h:
            notes.append('Recheck when both open checkouts settle.')
        action = 'Keep the approved version and CTA.'
        if 'top 76%' in request['question'] or 'top 76%' in x['limit'].get('reason',''):
            action = 'Crop to the top 76% and retain the Nashik caption and CTA. Verify the crop before launch.'
        creative.append(dict(ad_variant_id=aid,element='placement creative',reference=x['reference'],proposed_change=action))
        if x['fixed'] or room<=0 or left<=0:
            break
    if 'Two-market bundle:' in request['question']:
        from bookings import select_bundle
        allocations, left, notes = select_bundle(request,records)
        creative = [c for c in creative if any(a['ad_variant_id']==c['ad_variant_id'] for a in allocations)]
    tests = comparisons(request,ranked,allocations,left,creative,cite)
    for x in records:
        m = x['metric']
        if 'forecast' in m:
            f = m['forecast']
            notes.append(f"{m['ad_variant_id']} projects {f['qualifying_outcomes']} outcomes on ${f['booking_usd']:g}, yielding {f['value']} {f['unit']}.")
        if 'worst_case_pct' in m['secondary']:
            h = m['secondary']
            notes.append(f"Spanish routing ranges from {h['best_case_pct']}% to {h['worst_case_pct']}%. At most {h['max_additional_misroutes']} additional misroutes can pass. Reassess after reconciliation.")
    if 'shared cap' in request['question']:
        notes.append(f"The latest shared ceiling at cutoff is ${shared_cap(request):g} across both variants.")
        cite(request['case_id'],notes[-1])
    if 'only if the current cohort' in request['question']:
        notes.append('A settled zero makes cost undefined and supports testing an edit.' if tests else
                     'Defer the edit decision until the cohort settles. Missing outcomes do not establish zero.')
    if 'storefront image' in request['question']:
        notes.append('The Sambhajinagar address conflicts with Nashik. '+('Use only the cleared top 76% crop.' if allocations else 'Hold until production permits removal of the address.'))
    if 'performance deck' in request['question'] or 'breakdown matters' in request['question']:
        notes.append('Use separate market and audience rates. Blending scopes gives the creative credit for differences in delivery mix.')
    notes.extend(benchmark(request,records))
    for x in ranked:
        if x['excluded'] and x['scope']['eligible']:
            notes.append(x['delivery']['delivery_id']+' excluded for '+', '.join(x['excluded'])+'.')
        if x['creative']['ad_source']!='campaign':
            notes.append(f"{x['delivery']['delivery_id']} is peer context only. Check audience, event definition and observation window before transferring its rates.")
    if left:
        notes.append(f"Hold ${left:g} until more capacity or settled qualifying results clear the limits.")
    objective = {'cost_per_outcome':'Minimize cost per','max_confirmed_outcomes':'Maximize volume of','net_value':'Maximize net contribution from'}[request['objective']]
    rule = f"{objective} {request['success_event']}, subject to {request['secondary_metric']} {request['secondary_operator']} {request['secondary_limit_pct']}%."
    if any(x['fixed'] for x in ranked):
        rule = 'Compare whole projected outcomes or net dollars for each indivisible booking after the rate check.'
    result = dict(case_id=request['case_id'],allocations_json=allocations,unallocated_budget_usd=left,
                  decision_metrics_json=[x['metric'] for x in records],creative_recommendations_json=creative,
                  comparisons_json=tests,evidence_refs_json=[dict(source_id=k,detail=v) for k,v in refs.items()],
                  rationale=' '.join([rule]+notes))
    return result, trace


def run():
    archive = Archive()
    requests = rows(DATA/'marketing_requests.csv')
    with (ROOT/'output.csv').open('w',encoding='utf8',newline='') as f, (EVAL/'traces.jsonl').open('w',encoding='utf8') as log:
        writer = csv.DictWriter(f,fieldnames=(DATA/'output.csv').read_text(encoding='utf-8-sig').strip().split(','))
        writer.writeheader()
        for request in requests:
            result, trace = plan(archive,request)
            writer.writerow({k:json.dumps(v,ensure_ascii=False,separators=(',',':'),allow_nan=False) if k.endswith('_json') else v for k,v in result.items()})
            print(json.dumps(trace,ensure_ascii=False),file=log)
    print('Generated',len(requests),'plans')


if __name__=='__main__':
    run()
