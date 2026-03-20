from fritzconnection import FritzConnection

# Connect to the FRITZ!Box
fc = FritzConnection(address='192.168.1.1', user='weichelt', password='equalis88')


# Alle verfügbaren Services abrufen
services = fc.services

# Dictionary zur Speicherung der Daten
all_data = {}

# Alle Services durchgehen
for service in services:
    all_data[service] = {}
    try:
        # Aktionen des Services abrufen
        actions = fc.services[service].actions
        for action in actions:
            try:
                response = fc.call_action(service, action)
                all_data[service][action] = response  # Daten speichern
            except Exception as e:
                all_data[service][action] = f"Fehler: {e}"  # Fehler speichern
    except Exception as e:
        all_data[service] = f"Fehler beim Abrufen der Aktionen: {e}"

# Ergebnisse ausgeben
for service, actions in all_data.items():
    print(f"\n=== {service} ===")
    if isinstance(actions, dict):
        for action, result in actions.items():
            print(f"{action}: {result}")
    else:
        print(actions)
