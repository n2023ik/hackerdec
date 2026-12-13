"""Audit persisted requests, retrieval traces and plans against the original inputs."""
import csv
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from records import Archive, ROOT, DATA, rows
from main import plan, shared_cap

csv.field_size_limit(10**7)


def decode(row):
    return {k:json.loads(v) if k.endswith('_json') else v for k,v in row.items()}


def key(a):
    return a['ad_variant_id'],a['scope']['scope_id']


def split(plan_row):
    return sorted((key(a),a['allocation_usd']) for a in plan_row['allocations_json'])


def audit(r, t, y, source):
    issues = []
    def check(condition, message):
        if not condition and message not in issues:
            issues.append(message)

    check(t['request']==r and t['brief_text']==source['brief_text'] and r['campaign_id'] in t['brief_text'],'brief or request mismatch')
    check([{k:x[k] for k in raw} for x,raw in zip(t['records'],source['records'])]==source['records']
          and len(t['records'])==len(source['records']),'retrieval differs from cutoff snapshot')
    for k,v in y.items():
        if k.endswith('_json'):
            check(isinstance(v,list) and all(isinstance(obj,dict) for obj in v),'invalid array')
    ids = {v['source_id'] for v in y['evidence_refs_json'] if v['detail']}
    check(r['campaign_id'] in ids,'missing brief reference')
    metrics = {m['delivery_id']:m for m in y['decision_metrics_json']}
    tests = defaultdict(list)
    candidates = defaultdict(list)
    for x in t['records']:
        d,s,a = x['delivery'],x['scope'],x['creative']
        did = d['delivery_id']
        check({did,s['scope_id'],a['ad_id']}<=ids,'missing source ID')
        check(d['delivery_date']<=r['as_of'] and all(i['reported_on']<=r['as_of'] for k in ('outcomes','secondary','tests','segments') for i in x[k]),'future evidence')
        m = metrics[did]
        p,h = m['primary'],m['secondary']
        check(m==x['metric'] and key(m)==(a['ad_id'],s['scope_id']),'metric trace mismatch')
        check(p['name']==r['objective'] and h['name']==r['secondary_metric'] and h['operator']==r['secondary_operator'] and h['limit']==float(r['secondary_limit_pct']),'wrong objective or guardrail')
        if p['status']=='confirmed':
            n = p['qualifying_outcomes']
            check(any(o['event']==r['success_event'] and o['stage']=='outcome' and o['count']==n and o['report_id'] in ids and (o['settles_on'] or '')<=r['as_of'] for o in x['outcomes']),'unverified outcome')
            value = {'cost_per_outcome':d['spend_usd']/(n or 1),'net_value':n*p.get('unit_margin_usd',0)-d['spend_usd'],'max_confirmed_outcomes':n}[p['name']]
            check(abs(p['value']-value)<1e-5,'primary math')
            if 'forecast' in m:
                f = m['forecast']
                check(f['qualifying_outcomes']==math.floor(f['booking_usd']*n/d['spend_usd']+1e-9),'booking forecast')
        if h['status']=='confirmed':
            rate = 100*h['numerator']/h['denominator']
            passed = rate<=h['limit'] if h['operator']=='<=' else rate>=h['limit']
            check(abs(rate-h['value'])<1e-5 and h['meets_limit']==passed,'secondary math')
            check(any(i['report_id'] in ids and i['metric']==h['name'] and (i['numerator'],i['denominator'])==(h['numerator'],h['denominator']) for i in x['secondary']),'unverified secondary')
        for test in x['tests']:
            tests[test['comparison_id']].append((test,did))
        if not x['excluded']:
            candidates[key(m)].append(x)
    total = 0
    used = Counter()
    for allocation in y['allocations_json']:
        dollars = allocation['allocation_usd']
        total += dollars
        valid = candidates[key(allocation)]
        check(bool(valid),'unsupported placement')
        if not valid:
            continue
        x = max(valid,key=lambda i:i['score'])
        s = x['scope']
        used[s['scope_id']] += dollars
        check(s['eligible'] and x['creative']['ad_source']=='campaign' and x['creative']['campaign_id']==r['campaign_id'],'ineligible ad')
        check(x['metric']['secondary']['meets_limit'] is True and x['metric']['primary']['status']=='confirmed','unsupported funding')
        check(0<dollars<=x['cap'] and (not x['fixed'] or x['cap']==dollars),'ad limit')
        check(s['max_spend_usd'] is None or used[s['scope_id']]<=s['max_spend_usd']+1e-7,'market limit')
    left = float(y['unallocated_budget_usd'])
    check(left>=0 and abs(total+left-float(r['budget_usd']))<1e-6 and total<=shared_cap(r)+1e-6,'budget mismatch')
    if 'Two-market bundle:' in r['question']:
        alloc = y['allocations_json']
        check(10*sum(a['projected_uninstalls'] for a in alloc)<=sum(a['projected_installs'] for a in alloc),'combined cap')
        if 'every funded market' in r['question']:
            check(all(100*a['projected_uninstalls']<=12*a['projected_installs'] for a in alloc),'local rate cap')
    elif candidates:
        best = max(x['score'] for items in candidates.values() for x in items)
        check(any(x['score']==best for a in y['allocations_json'] for x in candidates[key(a)]),'best supported option omitted')
    for rec in y['creative_recommendations_json']:
        check(any(x['creative']['ad_id']==rec['ad_variant_id'] and rec['reference'] and rec['reference'] in (x['reference'],x['creative']['ad_copy'],x['creative']['cta']) for x in t['records']),'unverified creative reference')
    analyzed = {c['comparison_id']:c for c in y['comparisons_json'] if c['status']=='analyzed'}
    check(set(analyzed)==set(tests),'missing comparison')
    for cid,arms in tests.items():
        if cid in analyzed:
            c = analyzed[cid]
            check(all(test['arm_id'] in c['arms'] and did in c['finding'] and test['changed_element'] in c['varied'] and test['held_fixed'] in c['held_fixed'] for test,did in arms),'comparison evidence')
    for c in y['comparisons_json']:
        if c['status']=='proposed':
            check(len(set(c['arms']))==2 and c['held_fixed'] and c['varied'] and r['secondary_metric'] in c['decision_rule'] and r['objective'] in c['decision_rule'],'test design')
            if 'estimated_cost_usd' in c:
                check(c['available_for_test_usd']==left and c['fits_budget']==(c['estimated_cost_usd']<=left),'test budget')
            if 'result_date' in c:
                check('fits_deadline' in c,'test timing')
    return issues


def run():
    archive = Archive()
    samples = {x['case_id']:decode(x) for x in rows(DATA/'sample_output.csv')}
    matches = sum(split(plan(archive,r)[0])==split(samples[r['case_id']]) for r in rows(DATA/'sample_marketing_requests.csv'))
    requests = rows(DATA/'marketing_requests.csv')
    output = rows(ROOT/'output.csv')
    assert list(output[0])==(DATA/'output.csv').read_text(encoding='utf-8-sig').strip().split(',')
    traces = [json.loads(line) for line in (HERE/'traces.jsonl').read_text(encoding='utf8').splitlines()]
    assert len({r['case_id'] for r in requests})==len(output)==len(traces)==len(requests)
    lines = []
    failures = 0
    for r,t,row in zip(requests,traces,output):
        assert r['case_id']==row['case_id']==t['request']['case_id']
        y = decode(row)
        issues = audit(r,t,y,archive.retrieve(r))
        failures += bool(issues)
        result = 'REVIEW — '+', '.join(issues) if issues else 'PASS'
        lines.append(f"| {r['case_id']} | {result} | {len(t['records'])} | {len(y['comparisons_json'])} | {len(y['allocations_json'])} | {y['unallocated_budget_usd']} |")
    n = len(lines)
    summary = f"{n-failures}/{n} automated passes. {matches}/{len(samples)} sample allocation splits matched, including scope and amount."
    report = f"""# Campaign evaluation

{summary}

Checks cover dated retrieval, cited counts, arithmetic, scope and ad limits, ranking, creative references, comparison arms and proposed test fields. PASS describes these checks only. Human interpretation of media, assignment quality and free-text constraints can still be wrong. Scored requests have no supplied answer key.

| Request | Verdict | Deliveries | Comparisons | Funded lines | Held USD |
|---|---|---:|---:|---:|---:|
"""
    (HERE/'evaluation.md').write_text(report+'\n'.join(lines)+'\n',encoding='utf8')
    (HERE/'usage_report.md').write_text(f"""# Inference usage

The final batch processed {n} requests locally using Python, SQLite and reviewed creative annotations. No provider or model was called during inference. Development assistance is excluded.

| Provider | Model | Calls | Input tokens | Output tokens | Total tokens | Tokens per request | Estimated total USD | USD per request |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| None | None | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
""",encoding='utf8')
    print(summary)
    if failures:
        raise SystemExit(1)


if __name__=='__main__':
    run()
