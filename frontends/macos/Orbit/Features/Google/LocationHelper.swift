import CoreLocation
import Foundation
/// Approximate location for "near me": reduced-accuracy CoreLocation, asked for on first use, rounded to two decimals, and never stored.
@MainActor final class LocationHelper: NSObject, CLLocationManagerDelegate {
    enum Result { case ok(lat: Double, lng: Double); case unavailable(String) }
    private let manager = CLLocationManager()
    private var waiting: CheckedContinuation<Result, Never>?
    private var recent: (at: Date, lat: Double, lng: Double)?
    override init() { super.init(); manager.delegate = self; manager.desiredAccuracy = kCLLocationAccuracyReduced }
    func forget() { recent = nil }
    func coarse() async -> Result {
        if let recent, Date().timeIntervalSince(recent.at) < 300 { return .ok(lat: recent.lat, lng: recent.lng) }
        guard waiting == nil else { return .unavailable("A location request is already running. Ask the user for a city or area.") }
        guard CLLocationManager.locationServicesEnabled() else { return .unavailable("Location Services are off on this \(Platform.deviceNoun). Ask the user for a city or area.") }
        switch manager.authorizationStatus {
        case .denied, .restricted: return .unavailable("Location access is off. Ask the user for a city or area instead.")
        default: break
        }
        return await withCheckedContinuation { continuation in
            waiting = continuation
            if manager.authorizationStatus == .notDetermined { manager.requestWhenInUseAuthorization() } else { manager.requestLocation() }
            Task { try? await Task.sleep(for: .seconds(15)); self.finish(.unavailable("Finding the location took too long. Ask the user for a city or area.")) }
        }
    }
    private func finish(_ result: Result) {
        guard let continuation = waiting else { return }
        waiting = nil
        if case .ok(let lat, let lng) = result { recent = (Date(), lat, lng) }
        continuation.resume(returning: result)
    }
    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        Task { @MainActor in
            switch self.manager.authorizationStatus {
            case .denied, .restricted: self.finish(.unavailable("Location access is off. Ask the user for a city or area instead."))
            case .authorizedAlways, .authorizedWhenInUse: if self.waiting != nil { self.manager.requestLocation() }
            default: break
            }
        }
    }
    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let fix = locations.last else { return }
        let lat = GoogleModel.roundCoarse(fix.coordinate.latitude), lng = GoogleModel.roundCoarse(fix.coordinate.longitude)
        Task { @MainActor in self.finish(.ok(lat: lat, lng: lng)) }
    }
    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        Task { @MainActor in self.finish(.unavailable("The location is unavailable. Ask the user for a city or area.")) }
    }
}
