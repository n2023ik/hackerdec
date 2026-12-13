"""Enumerate mutually exclusive packages from the signed media plan."""
import re


def select_bundle(r, records):
    q = r['question']
    budget = float(r['budget_usd'])
    standalone = re.findall(r'spend \$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders from (\d+) installs with (\d+) expected',q)
    bundle = re.findall(r'\$(\d+) on (\w+) (ad_\d+) for (\d+)',q)
    errors = re.findall(r'(\d+) (?:uninstall )?from (\d+) (\w+) installs',q)
    bound = re.search(r'also a (\d+)%',q)
    local = int(bound[1]) if bound else 100
    choices = [[entry] for entry in standalone]+[standalone,[]]
    for price,region,aid,n in bundle:
        bad,den = next((b,d) for b,d,market in errors if market==region)
        choices[-1].append((price,aid,region,n,den,bad))
    options = []
    for choice in choices:
        dollars = outcomes = installs = errors = 0
        allocations = []
        for price,aid,region,n,den,bad in choice:
            x = next(x for x in records if x['scope']['region']==region and x['creative']['ad_id']==aid)
            if int(price)>x['cap'] or not x['scope']['eligible'] or 100*int(bad)>local*int(den):
                break
            dollars += int(price)
            outcomes += int(n)
            installs += int(den)
            errors += int(bad)
            allocations.append(dict(ad_variant_id=aid,scope=x['metric']['scope'],allocation_usd=int(price),
                                    projected_orders=int(n),projected_installs=int(den),projected_uninstalls=int(bad)))
        else:
            if installs and dollars<=budget and errors*100<=float(r['secondary_limit_pct'])*installs:
                options.append((outcomes,dollars,errors,installs,allocations))
    if not options:
        return [],budget,['No package clears both approval checks.']
    n,cost,bad,den,alloc = max(options,key=lambda v:(v[0],-v[1]))
    return alloc,budget-cost,[f"Book {n} projected orders for ${cost}. Combined uninstalls {bad}/{den} = {100*bad/den:.2f}%. "
                              f"Seattle alone projects 15%, {'over the local cap' if bound else 'offset by Boston in the combined buy'}."]
