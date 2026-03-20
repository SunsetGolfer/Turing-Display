from fritzconnection import FritzConnection

# Ersetzen Sie '192.168.178.1' durch die IP-Adresse Ihrer FRITZ!Box
# Geben Sie Ihren Benutzernamen und Ihr Passwort ein
fc = FritzConnection(address='192.168.1.1', user='weichelt', password='equalis88')

# Abrufen von Router-Modellinformationen
model_info = fc.call_action('DeviceInfo', 'GetInfo')
print(model_info)

