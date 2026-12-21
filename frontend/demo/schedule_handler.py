"""Winter Lab's booking import reads only the current guest's in-memory kitchen."""


def get_schedule_for_date(client, table, day):
    return client.schedule(day.isoformat())
