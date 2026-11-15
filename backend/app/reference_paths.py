"""Address declared resource slots and ordered list items without inspecting user values."""
import copy


def entries(registration, raw):
    for slot in registration.reference_slots:
        if raw.get(slot) is not None:
            yield slot, slot, raw[slot]
    for slot in registration.reference_lists:
        if isinstance(raw.get(slot), list):
            for index, value in enumerate(raw[slot]):
                yield f'{slot}:{index}', slot, value


def read(raw, path):
    slot, sep, index = path.partition(':')
    return raw[slot][int(index)] if sep else raw[slot]


def write(raw, path, value):
    slot, sep, index = path.partition(':')
    if sep:
        raw[slot][int(index)] = value
    else:
        raw[slot] = value


def binding(registration, raw, path):
    slot, sep, index = path.partition(':')
    if not sep and slot in registration.reference_slots:
        return slot
    if sep and slot in registration.reference_lists and index.isdecimal() and str(int(index)) == index:
        values = raw.get(slot)
        if isinstance(values, list) and int(index) < len(values) and isinstance(values[int(index)], dict):
            return slot
    raise ValueError('未知数据端口：'+path)


def substitute(raw, references, resolve):
    result = copy.deepcopy(raw)
    for path, upstream in references.items():
        previous = read(result, path)
        write(result, path, {**{k:v for k,v in previous.items() if k not in ('node_id','kind','id','version')}, **resolve(upstream)})
    return result
