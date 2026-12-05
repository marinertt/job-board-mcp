@live_public
Feature: Live free public sources
  Scenario Outline: The public source returns current listings without a key
    Given the live free <source> catalog source
    When the free public source is searched
    Then live public jobs are returned with source links

    Examples:
      | source       |
      | globaljobs   |
      | builtin_jobs |
