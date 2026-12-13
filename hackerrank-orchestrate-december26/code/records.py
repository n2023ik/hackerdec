"""Read-only evidence tools. Each API request owns a dated snapshot."""
import csv
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'dataset'


def rows(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


class Archive:
    def __init__(self):
        self.briefs = {}
        for path in DATA.glob('campaign_briefs/*.md'):
            body = path.read_text(encoding='utf8')
            self.briefs[re.search(r'campaign_\d+', body)[0]] = (path.name, body)
        self.index = {}
        for table, key in dict(case_scopes='case_id', ads='ad_id', delivery_report='scope_id',
                               ad_limits='scope_id', outcome_reports='delivery_id',
                               secondary_reports='delivery_id', ab_tests='delivery_id',
                               video_segment_metrics='delivery_id').items():
            db = sqlite3.connect((DATA / (table + '.sqlite')).as_uri() + '?mode=ro', uri=True)
            db.row_factory = sqlite3.Row
            bucket = self.index[table] = defaultdict(list)
            for row in db.execute('SELECT * FROM ' + table):
                bucket[row[key]].append(dict(row))
            db.close()

    def retrieve(self, request):
        cutoff = request['as_of']
        def visible(table, key):
            return [r for r in self.index[table][key]
                    if all(r.get(k, '') <= cutoff for k in ('delivery_date','reported_on','effective_on'))]

        name, brief = self.briefs[request['campaign_id']]
        records = []
        requested = set(re.findall(r'delivery_\d+',request['question']))
        scopes = list(self.index['case_scopes'][request['case_id']])
        if requested:
            scopes.extend(s for s in self.index['case_scopes'][None]
                          if any(d['delivery_id'] in requested for d in visible('delivery_report',s['scope_id'])))
        for scope in scopes:
            sid = scope['scope_id']
            for d in visible('delivery_report', sid):
                did, aid = d['delivery_id'], d['ad_id']
                if scope['case_id'] is None and did not in requested:
                    continue
                limits = [l for l in visible('ad_limits', sid) if l['ad_id'] == aid]
                limit = max(limits, key=lambda l: (l['effective_on'], l['reported_on']), default={})
                records.append(dict(scope=scope, delivery=d, creative=self.index['ads'][aid][0],
                                    limit=limit, outcomes=visible('outcome_reports', did),
                                    secondary=visible('secondary_reports', did),
                                    tests=visible('ab_tests', did), segments=visible('video_segment_metrics', did)))
        return dict(request=request, brief=name, brief_text=brief, records=records)
