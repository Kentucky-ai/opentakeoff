"""A $0.00 price is a price only when someone said so (W9). An import's explicit 0 is "intentionally free" (costbook:
"enter 0 only if intentionally free"; the drop asks "It really is free"), so the import leaves the "price confirmed" mark
on it; the Library reads an unmarked $0.00 or sub-cent price as still to price. Any later change of the price takes the
mark away, as a stated price takes the "sample" mark away."""
import costbook
import costbook_review

CSV = (b'Item #,Product Description,UOM,Unit Cost,Category\n'
       b'FR-1,Fictional free sleeve,EA,0,material\n'
       b'TL-1,Fictional tile,SF,4.50,material\n')


def _import(data=CSV):
    first = costbook.preview('items', data, 'list.csv')
    mapping = {**first['suggested_mapping'], 'name': 'Product Description'}
    preview = costbook.preview('items', data, 'list.csv', mapping)
    assert not preview['row_errors'] and not preview['conflict'], preview
    return costbook.commit(preview['preview_id'], name='Fictional list')


def _by_name():
    return {r['name']: r['id'] for r in costbook.load()['items'].values()}


def test_an_imported_zero_is_marked_confirmed_and_a_real_price_is_not():
    _import()
    ids = _by_name()
    tags = costbook_review.tags()
    assert costbook_review.CONFIRMED_TAG in tags.get(ids['Fictional free sleeve'], [])
    assert costbook_review.CONFIRMED_TAG not in tags.get(ids['Fictional tile'], [])


def test_a_changed_price_loses_the_mark_wherever_it_changes():
    _import()
    sleeve = _by_name()['Fictional free sleeve']
    costbook.put('items', sleeve, {**costbook.load()['items'][sleeve], 'unit_cost': 0.004}, by='Fictional admin')
    assert costbook_review.CONFIRMED_TAG not in costbook_review.tags().get(sleeve, [])
    # confirmed again by hand, then a bulk change moves it: the mark goes
    costbook_review.set_tags([sleeve], add=[costbook_review.CONFIRMED_TAG])
    costbook.bulk_adjust('items', 10, apply=True, by='Fictional admin', all_rows=True)
    assert costbook_review.CONFIRMED_TAG not in costbook_review.tags().get(sleeve, [])


def test_an_edit_that_keeps_the_price_keeps_the_mark():
    _import()
    sleeve = _by_name()['Fictional free sleeve']
    costbook.put('items', sleeve, {**costbook.load()['items'][sleeve], 'vendor': 'Fictional supply'}, by='Fictional admin')
    assert costbook_review.CONFIRMED_TAG in costbook_review.tags().get(sleeve, [])
