"""GraphQL documents of the DBB.Scores app (NBN23), copied unchanged.

teamSchedule, getTeam and GetPlayerInfo: recorded with the app 2026-12-13
(``tests/fixtures/nbn23_*``); the others from the app bundle (version 2.17.0).
Photos are queried by the app but never read by this integration.
"""

TEAM_SCHEDULE = """query teamSchedule($projectKey: String!, $competitionFid: String!, $teamFid: String!) {
  teamMatch(
    projectKey: $projectKey
    competitionFid: $competitionFid
    teamFid: $teamFid
  ) {
    fid
    court {
      place
      address
      town
      __typename
    }
    date
    winner
    homeTeam {
      id
      name
      logo
      stats {
        wins
        losses
        __typename
      }
      __typename
    }
    awayTeam {
      id
      name
      logo
      stats {
        wins
        losses
        __typename
      }
      __typename
    }
    scores {
      total {
        homeScore
        awayScore
        __typename
      }
      partials {
        homeScore
        awayScore
        period
        __typename
      }
      __typename
    }
    configuration {
      periodNum
      __typename
    }
    timeStatus {
      status
      period
      time
      __typename
    }
    hasVideo
    __typename
  }
}
"""

GET_TEAM = """query getTeam($projectKey: String!, $competitionFid: String!, $fid: String) {
  team(projectKey: $projectKey, competitionFid: $competitionFid, fid: $fid) {
    fid
    projectKey
    cmKey
    competitionFid
    name
    clubId
    logo
    competition {
      freeContent
      statsType
      name
      __typename
    }
    stats {
      wins
      loses
      pointsPerGame
      opponentsPointsPerGame
      __typename
    }
    players {
      fid
      name
      lastName
      photo
      stats {
        games
        pointsPerGame
        __typename
      }
      __typename
    }
    __typename
  }
}
"""

GET_PLAYER_INFO = """query GetPlayerInfo($projectKey: String!, $competitionFid: String!, $teamFid: String!, $fid: String!) {
  player(
    projectKey: $projectKey
    competitionFid: $competitionFid
    fid: $fid
    teamFid: $teamFid
  ) {
    fid
    name
    lastName
    photo
    competition {
      freeContent
      season {
        id
        __typename
      }
      __typename
    }
    uniquePlayer {
      id
      __typename
    }
    team {
      name
      logo
      fid
      cmKey
      __typename
    }
    stats {
      games
      fibaRating
      pointsPerGame
      points
      reboundPerGame
      assistsPerGame
      freeThrows
      freeThrowsMade
      freeThrowsFail
      shotsInArc
      shotsOutArc
      freeThrowsPercent
      shotsInArcPercent
      shotsOutArcPercent
      timePlayed
      inArcThrowsMade
      inArcThrowsFailed
      outArcThrowsMade
      outArcThrowsFailed
      offensiveRebounds
      defensiveRebounds
      turnovers
      steals
      blocks
      plusMinus
      totalRebounds
      assists
      fouls
      __typename
    }
    __typename
  }
}
"""

BOXSCORES_BY_TEAM = """query BoxscoresByTeam($projectKey: String!, $competitionFid: String!, $teamFid: String!) {
  teamBoxscores(projectKey: $projectKey, competitionFid: $competitionFid, teamFid: $teamFid) {
    projectKey
    competitionFid
    teamFid
    playerFid
    games
    timePlayed
    points
    assists
    fouls
    receivedFouls
    plusMinus
    offensiveRebounds
    defensiveRebounds
    steals
    turnovers
    blocks
    receivedBlocks
    inArcThrowsMade
    inArcThrowsFailed
    inArcThrowsPercentage
    outArcThrowsMade
    outArcThrowsFailed
    outArcThrowsPercentage
    freeThrowsMade
    freeThrowsFailed
    freeThrowsPercentage
    pointsAVG
    timePlayedAVG
    foulsAVG
    plusMinusAVG
    offensiveReboundsAVG
    defensiveReboundsAVG
    stealsAVG
    turnoversAVG
    blocksAVG
    assistsAVG
    inArcThrowsAVG
    outArcThrowsAVG
    freeThrowsMadeAVG
  }
}
"""

MATCH_BOXSCORE = """query MatchBoxscore($matchFid: String!, $projectKey: String!) {
  matchBy(fid: $matchFid, projectKey: $projectKey) {
    boxscore {
      homeTeam {
        players {
          player {
            fid
            name
            lastName
            number
          }
          stats {
            points
          }
        }
      }
      awayTeam {
        players {
          player {
            fid
            name
            lastName
            number
          }
          stats {
            points
          }
        }
      }
    }
  }
}
"""

MATCHES_STATUS = """query MatchesStatus($keys: [MatchKeys]!) {
  matchesBy(keys: $keys) {
    fid
    scores {
      total {
        homeScore
        awayScore
      }
      partials {
        homeScore
        awayScore
        period
      }
    }
    timeStatus {
      status
      period
      time
    }
  }
}
"""

CREATE_USER = """mutation CreateUser($user: IUser!) {
  upsertUser(user: $user)
}
"""
