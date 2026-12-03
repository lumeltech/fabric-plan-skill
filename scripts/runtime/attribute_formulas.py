"""Planning dimension attributes registered on a visual and referenced by Formula measures."""
from uuid import UUID

from .identity import xxh3


def attribute_ref(item_id):
    """Resolve a registration UUID to the native formula operand, preserving its exact text."""
    UUID(item_id)
    return 'Attr_' + str(xxh3(item_id))


def attribute_refs(item_ids):
    """Formula operands for several attribute registrations, keyed by registration UUID."""
    return {item_id: attribute_ref(item_id) for item_id in item_ids}


def attribute_items(model, sheet):
    columns = {f['id']: f for f in model['fields'] if f['columnType'] == 'Column'}
    axes = set(sheet.get('rows', [])) | set(sheet.get('columns', []))
    seen = set()
    items = []

    def column_ref(key):
        return dict(table=columns[key]['tableName'], column=columns[key]['columnName'])

    for item in sheet['attributes']:
        item_id = item['id']
        identity = UUID(item_id)
        if identity in seen:
            raise ValueError('Duplicate attribute registration ID')
        seen.add(identity)
        owner, attribute = item['owner'], item['field']
        if owner not in axes or owner not in columns or attribute not in columns:
            raise ValueError('Resolve the attribute owner on the sheet and its field in the model')
        items.append(dict(id=item_id, owner=column_ref(owner), attribute=column_ref(attribute)))
    return {'items': items}
