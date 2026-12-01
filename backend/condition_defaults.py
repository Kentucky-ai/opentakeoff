"""Trade changes clear untouched generated lines and retain personal edits for review."""
import hashlib
import json


def signature(row):
    return hashlib.sha256(json.dumps({k:v for k,v in row.items() if k!='default_binding'},
        sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def stamp(condition):
    for row in condition.get('buildup') or []:
        if row.get('src') in ('recipe','substrate','labor','decision','document'):
            row['default_binding']={'trade':condition.get('trade') or 'flooring','signature':signature(row)}


def reconcile(previous,incoming):
    old={c.get('id'):c for c in previous.get('conditions') or []}
    for condition in incoming.get('conditions') or []:
        prior=old.get(condition.get('id'))
        if not prior or (prior.get('trade') or 'flooring')==(condition.get('trade') or 'flooring'):continue
        previous_rows={r.get('key'):r for r in prior.get('buildup') or []}
        kept=[];review=[]
        for row in condition.get('buildup') or []:
            original=previous_rows.get(row.get('key'))
            if original is None:kept.append(row);continue # A newly selected assembly belongs to the new trade.
            binding=row.get('default_binding') or {}
            generated=(binding.get('signature')==signature(row) and binding.get('trade')==(prior.get('trade') or 'flooring'))
            # Older unmodified recipe/labor placeholders have no fingerprint.
            # Unknown provenance, custom coverage/spec/waste and proposals remain reviewable.
            legacy=(not binding and row==original and row.get('src') in ('recipe','substrate','labor','decision')
                    and not row.get('spec') and row.get('waste_src')!='condition' and not row.get('origin'))
            if row.get('src') in ('manual','edited') or (row.get('origin') or {}).get('reviewed') is False:
                generated=legacy=False
            if generated or legacy:continue
            kept.append(row);review.append(row.get('key'))
        condition['buildup']=kept
        if review:
            condition['buildup_review']={'previous_trade':prior.get('trade') or 'flooring','retained_keys':review,
                'message':'Trade changed. Your edited or unverified lines were kept. Review them before pricing; remove a line only if you want to discard it.'}
        else:condition.pop('buildup_review',None)
