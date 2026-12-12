"""Constants for the DBB Basketball integration."""

DOMAIN = "dbb_basketball"
PLATFORMS = ["sensor"]

CONF_TEAM_ID = "team_id"
CONF_PLAYER_PERSON_ID = "player_person_id"

BASE_URL = "https://www.basketball-bund.net/rest"
REQUEST_TIMEOUT = 30
# League scorers page (HTML, no REST equivalent); used for the league rank only.
SCORERS_URL = "https://www.basketball-bund.net/statistik.do?reqCode=statBesteWerfer&liga_id={liga_id}&_top=-1"

ATTRIBUTION = "Daten: Deutscher Basketball Bund (basketball-bund.net)"
