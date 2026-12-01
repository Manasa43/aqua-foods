def clean_id(value):
    return str(value or '').strip()


def required_record(records, record_id):
    target_id = clean_id(record_id)
    if not target_id:
        return None
    for record in records or []:
        if isinstance(record, dict) and clean_id(record.get('id')) == target_id:
            return record
    return None