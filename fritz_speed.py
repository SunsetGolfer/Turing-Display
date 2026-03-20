from fritzconnection import FritzConnection

# Ersetzen Sie '192.168.178.1' durch die IP-Adresse Ihrer FRITZ!Box
# Geben Sie Ihren Benutzernamen und Ihr Passwort ein
fc = FritzConnection(address='192.168.1.1', user='weichelt', password='equalis88')

# Abrufen der Verbindungsinformationen der WAN-IP-Verbindung
wan_info = fc.call_action('WANCommonIFC1', 'GetAddonInfos')

# Extrahieren der aktuellen Upload- und Download-Geschwindigkeiten (maximal)
upload_speed = wan_info.get('NewByteSendRate')
download_speed = wan_info.get('NewByteReceiveRate')

# Extrahieren der Gesamtzahl der gesendeten und empfangenen Bytes
bytes_sent = wan_info.get('NewTotalBytesSent')
bytes_received = wan_info.get('NewTotalBytesReceived')

# Ausgabe der Geschwindigkeiten in Mbit/s und der übertragenen Bytes
if upload_speed and download_speed:
    print(f"Maximale Upload-Geschwindigkeit: {upload_speed / 100_000:.2f} Mbit/s")
    print(f"Maximale Download-Geschwindigkeit: {download_speed / 100_000:.2f} Mbit/s")
else:
    print("Fehler beim Abrufen der Geschwindigkeiten.")

if bytes_sent and bytes_received:
    print(f"Gesendete Bytes: {bytes_sent}")
    print(f"Empfangene Bytes: {bytes_received}")
else:
    print("Fehler beim Abrufen der übertragenen Bytes.")

