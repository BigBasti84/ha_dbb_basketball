"""Constants for the DBB Basketball integration."""

DOMAIN = "dbb_basketball"
PLATFORMS = ["sensor", "binary_sensor"]

CONF_TEAM_ID = "team_id"
CONF_PLAYER_PERSON_ID = "player_person_id"
CONF_NBN23_PLAYER_FID = "nbn23_player_fid"

# DBB.Scores account entry (single instance, same domain as the team entries)
CONF_ENTRY_TYPE = "entry_type"
ENTRY_TYPE_ACCOUNT = "account"
CONF_API_KEY = "api_key"
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_DEVICE_ID = "device_id"
ACCOUNT_UNIQUE_ID = "dbb_scores_account"
ACCOUNT_TITLE = "DBB.Scores-Konto"
DATA_ACCOUNT = f"{DOMAIN}_nbn23_account"

BASE_URL = "https://www.basketball-bund.net/rest"
REQUEST_TIMEOUT = 30
# League scorers page (HTML, no REST equivalent); used for the league rank only.
SCORERS_URL = "https://www.basketball-bund.net/statistik.do?reqCode=statBesteWerfer&liga_id={liga_id}&_top=-1"

ATTRIBUTION = "Daten: Deutscher Basketball Bund (basketball-bund.net)"
