@component
Feature: Job search components
  Scenario: Profile validation preserves supplied values
    When a profile containing an email is validated
    Then the profile preserves the supplied email

  Scenario: Search preserves content and deduplicates adapter results
    Given a public board returns duplicate postings containing an email
    When the configured board is searched
    Then one unchanged posting passes and one duplicate is counted

  Scenario: Dependency failures remain explicit
    Given a public board is unavailable
    When the configured board is searched
    Then the search reports an incomplete source instead of a confirmed empty result

  Scenario: REST validation requires a session
    When profile validation is requested without a session
    Then the REST response status is 401

  Scenario: Blank profile validation defaults to Everything
    When an empty profile is validated
    Then its active profile is Everything with no restrictions

  Scenario: Omitted criteria default to unrestricted lists
    When a profile with only a title is validated
    Then its title is preserved and other criteria are unrestricted

  Scenario: The supplied source catalog preserves all connection profiles
    When the supplied source catalog is validated
    Then every source is retained with its connection requirements

  Scenario: A reference-only catalog is not a successful empty search
    When a reference-only catalog is searched
    Then the search rejects the missing source configuration
