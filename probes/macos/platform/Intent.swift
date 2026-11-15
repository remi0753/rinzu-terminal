import AppIntents

struct Phase0ProbeIntent: AppIntent {
  static let title: LocalizedStringResource = "Rinzu Phase 0 Probe"

  func perform() async throws -> some IntentResult {
    .result()
  }
}
