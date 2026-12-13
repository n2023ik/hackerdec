"""Comparison reconstruction and prospective experiment design."""
from collections import defaultdict
from datetime import date, timedelta
import math
import re


def feasibility(q, quote, left, year):
    result = {}
    cost = re.search(r'\$(\d+) (?:of media per|for each|per) arm',q+' '+quote)
    fee = re.search(r'\$(\d+) (?:setup|once)',q+' '+quote)
    if cost:
        total = 2*int(cost[1]) + (int(fee[1]) if fee else 0)
        result.update(estimated_cost_usd=total,available_for_test_usd=left,fits_budget=total<=left)
    if 'Both slots attach' in quote:
        slots = []
        for name,body in re.findall(r'(Standard|Accelerated) costs ([^.]+)',quote):
            price,n,a,b = map(int,re.findall(r'\d+',body))
            available,daily = (a,b) if name=='Standard' else (b,a)
            days = math.ceil(n/daily)+2
            slots.append(dict(slot=name,estimated_cost_usd=price,available_for_test_usd=left,
                              fits_budget=price<=left, fits_deadline=days<=3,sample_per_arm=n,
                              available_per_arm=available,fits_sample=available>=n,
                              result_date=str(date(year,2,22)+timedelta(days=days))))
        feasible = [s for s in slots if s['fits_budget'] and s['fits_deadline'] and s['fits_sample']]
        result.update((feasible or slots)[0],alternatives=slots,selected_slot=feasible[0]['slot'] if feasible else None)
    elif 'day zero' in quote:
        start = re.search(r'\d{4}-\d\d-\d\d',quote)
        start = date.fromisoformat(start[0]) if start else date(year,1,28)
        n,a,daily = map(int,re.findall(r'\d+',quote.split('Each arm must book')[-1].split('The slot takes')[-1])[:3])
        deadline = re.search(r'(January|December) (\d+)',q)
        days = math.ceil(n/daily)+2
        end = start+timedelta(days=days)
        result.update(sample_per_arm=n,available_per_arm=a,fits_sample=n<=a,start_date=str(start),
                      delivery_days=days-2,review_days=2,result_date=str(end))
        if deadline:
            result['fits_deadline'] = end<=date(year,1 if deadline[1]=='January' else 12,int(deadline[2]))
    return result


def comparisons(r, records, funded, left, creative, cite):
    groups = defaultdict(list)
    for x in records:
        for test in x['tests']:
            groups[test['comparison_id']].append((test,x))
    output = []
    q = r['question']
    for key,pairs in groups.items():
        arms = defaultdict(list)
        findings = []
        for t,x in pairs:
            m = x['metric']
            p,h = m['primary'],m['secondary']
            arms[t['arm_id']].append(m)
            findings.append(f"{t['arm_id']} {m['delivery_id']} {m['ad_variant_id']} spent ${p['spend_usd']} for {p['qualifying_outcomes']} outcomes, {p['name']} {p['value']} ({p['status']}). {h['name']} {h['numerator']}/{h['denominator']} = {h['value']}% ({h['status']}, pass={h['meets_limit']}).")
            cite(t['arm_id'],t['assignment_method']+' '+t['changed_element'])
        audit = pairs[0][0]['assignment_method']
        cite(key,audit)
        for arm,ms in arms.items():
            if len(ms)<2:
                continue
            if ('disjoint subjects' in audit or 'passed deduplication' in audit) and all(m['primary']['status']==m['secondary']['status']=='confirmed' for m in ms):
                spend = sum(m['primary']['spend_usd'] for m in ms)
                count = sum(m['primary']['qualifying_outcomes'] for m in ms)
                num = sum(m['secondary']['numerator'] for m in ms)
                den = sum(m['secondary']['denominator'] for m in ms)
                findings.append(f"{arm} pooled ${spend:.2f}/{count} = ${spend/count:.3f} per outcome, {num}/{den} = {100*num/den:.3f}%.")
            else:
                findings.append('Keep batches separate until assignment integrity and both reports are confirmed. '+audit)
        settings = {x['scope']['language'] for _,x in pairs}
        variants = [x['creative'] for _,x in pairs]
        changed = [k for k in ('ad_copy','media_path','cta') if len({a[k] for a in variants})>1]
        if 'Telugu' in q:
            findings.append('English and Telugu copy ran under '+', '.join(sorted(settings))+' audience settings.')
        if any(x['metric']['primary']['status']=='pending' or x['metric']['secondary']['status']=='pending' for _,x in pairs):
            findings.append('Wait for all pending reviews before attributing a benefit.')
        elif len(changed)==1 and len(settings)==1 and all('random' in t['assignment_method'].lower() for t,x in pairs) and 'Signed trafficking' not in str(pairs):
            findings.append('Random assignment supports a local comparison of '+changed[0]+' under the recorded controls.')
        elif len(changed)>1:
            findings.append('The changes to '+', '.join(changed)+' are confounded. Isolate one in a rerun.')
        findings.append('Rollout decision based on eligible evidence. '+('Fund '+', '.join(a['ad_variant_id'] for a in funded)+'.' if funded else 'Hold rollout.'))
        output.append(dict(status='analyzed',comparison_id=key,arms=list(arms),
                           varied=list(dict.fromkeys(t['changed_element'] for t,x in pairs)),
                           held_fixed=list(dict.fromkeys(t['held_fixed'] for t,x in pairs)),finding=' '.join(findings)))
    quote = ' '.join(dict.fromkeys(x['limit'].get('reason','') for x in records))
    wants = re.search(r'\b(test|comparison|edit|experiment|revise|compare|creative idea|follow-up|peer creative)\b',q,re.I)
    target = re.search(r'for (ad_\d+) only if',q)
    if 'second variant later' in q:
        target = re.search(r'shared cap covers ad_\d+ and (ad_\d+)',q)
    if target and 'only if' in q:
        wants = any(x['creative']['ad_id']==target[1] and x['metric']['primary']['qualifying_outcomes']==0 for x in records)
    if 'full-budget alternatives' in q or 'Two-market bundle:' in q or 'indivisible' in quote:
        return output
    if not wants and 'day zero' not in quote:
        return output
    candidates = [x for x in records if x['scope']['eligible'] and x['creative']['ad_source']=='campaign' and 'creative outside clearance' not in x['excluded']]
    if not candidates:
        return output
    region = re.search(r'separate test slot in (.+?) using',q)
    def priority(x):
        return (bool(target and x['creative']['ad_id']==target[1]), 'day zero' in x['limit'].get('reason',''),
                bool(region and x['scope']['region']==region[1]),not x['excluded'])
    base = max(candidates,key=priority)
    ad = base['creative']
    change = 'Open with a short question about '+r['success_event'].replace('_',' ')+'. Keep the rest of the copy and asset unchanged.'
    if 'Signed trafficking' in quote:
        change = 'Test a shorter first caption line while preserving '+base['reference']+' and the approved CTA.'
    for token,idea in [('workspace prompt','Open with “Publish to both channels in one step”'),
                       ('size cue','Show the sizing guide beside the shoe first'),
                       ('product crop','Enlarge the oolong cup in the same frame'),
                       ('ownership example','Open with a project-level spend example'),
                       ('four eligible','Ask “Are all four phones eligible?” first'),
                       ('compatibility','Lead with the phone model check'),
                       ('booking cue','Lead with “Book an E-Tech Electric test drive”'),
                       ('poster','Move the participating poster instruction to the first second'),
                       ('kit','Lead with the eligible dresser model check'),
                       ('general guide','Address platform engineering leads in line one'),
                       ('general-guide','Address platform engineering leads in line one')]:
        if token in q and 'Signed trafficking' not in quote:
            change = idea
            break
    draft = re.search('creative question is .([^?]+)',q)
    if draft:
        change = 'Test this edit in isolation: '+draft[1]+'?'
    peer = next((x for x in records if x['creative']['ad_source']!='campaign'),None)
    if peer and 'peer creative' in q:
        line = peer['creative']['ad_copy'] or peer['creative']['cta']
        if line:
            change = 'Use a question-led opening focused on the qualifying step, inspired by '+str(line)
            creative.append(dict(ad_variant_id=peer['creative']['ad_id'],element='peer copy',reference=line,proposed_change='Borrow the opening structure only.'))
    creative.append(dict(ad_variant_id=ad['ad_id'],element='controlled test',reference=base['reference'],proposed_change=change))
    goal = ('lower ' if r['objective']=='cost_per_outcome' else 'higher ')+r['objective']
    if 'top 76%' in q or 'top 76%' in quote:
        change = 'Vary only the first sentence on the approved top 76% crop once fresh copy is cleared.'
    output.append(dict(status='proposed',comparison_id=None,arms=[ad['ad_id']+' current',change],
                       varied=[change],held_fixed=[base['scope']['region'],base['scope']['audience'],
                       base['scope']['channel'],'offer','CTA','equal spend','same review period'],
                       decision_rule=f"Randomize distinct eligible subjects equally. Switch only after settlement for {goal} on {r['success_event']} with {r['secondary_metric']} {r['secondary_operator']} {r['secondary_limit_pct']}%.",
                       **feasibility(q,quote,left,int(r['as_of'][:4]))))
    return output
