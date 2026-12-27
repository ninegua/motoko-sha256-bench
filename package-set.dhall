let Package =
    { name : Text, version : Text, repo : Text, dependencies : List Text }
in
    [
      { name = "sha2"
      , version = "0.4.0"
      , repo = "https://github.com/research-ag/sha2"
      , dependencies = [] : List Text
      },
      { name = "core"
      , version = "v2.7.2"
      , repo = "https://github.com/caffeinelabs/motoko-core"
      , dependencies = [] : List Text
      }
    ] : List Package
