import Foundation

enum CCAPIError: LocalizedError {
    case unreachable(String)
    case http(Int, String)
    case missingEndpoint(String)
    case noPhotos(String)

    var errorDescription: String? {
        switch self {
        case .unreachable(let m): return "Can't reach the camera: \(m). Check the IP on its CCAPI screen and that the phone is on the same Wi-Fi."
        case .http(503, let m): return "Camera busy (\(m)). Leave menus/playback on the camera and retry."
        case .http(let code, let m): return "Camera returned HTTP \(code): \(m)"
        case .missingEndpoint(let e): return "This camera doesn't offer the '\(e)' endpoint."
        case .noPhotos(let m): return m
        }
    }
}

/// Canon CCAPI over plain HTTP on the local network. Mirrors python/canon_tuner/ccapi.py.
actor CCAPIClient {
    let baseURL: URL
    private var endpoints: [String: String] = [:]
    private let session: URLSession

    init(host: String, port: Int = TunerConfig.defaultPort) {
        baseURL = URL(string: "http://\(host):\(port)")!
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 15
        // Camera AP mode has no internet; let iOS keep cellular for the Claude call.
        cfg.waitsForConnectivity = false
        session = URLSession(configuration: cfg)
    }

    // MARK: HTTP

    private func url(_ path: String) -> URL {
        path.hasPrefix("http") ? URL(string: path)! : URL(string: baseURL.absoluteString + path)!
    }

    private func data(_ method: String, _ path: String, body: Any? = nil) async throws -> Data {
        var req = URLRequest(url: url(path))
        req.httpMethod = method
        if let body {
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, resp): (Data, URLResponse)
        do { (data, resp) = try await session.data(for: req) }
        catch { throw CCAPIError.unreachable(error.localizedDescription) }
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else {
            let msg = (try? JSONDecoder().decode(JSONValue.self, from: data))?["message"]?.description
                ?? String(decoding: data, as: UTF8.self)
            throw CCAPIError.http(code, msg)
        }
        return data
    }

    private func json(_ method: String = "GET", _ path: String, body: Any? = nil) async throws -> JSONValue {
        let d = try await data(method, path, body: body)
        return d.isEmpty ? .object([:]) : try JSONDecoder().decode(JSONValue.self, from: d)
    }

    // MARK: Discovery

    /// GET /ccapi lists endpoints per API version; keep the newest version of each.
    func discover() async throws {
        guard case .object(let listing) = try await json("/ccapi") else { return }
        for version in listing.keys.sorted() {
            guard case .array(let eps)? = listing[version] else { continue }
            for ep in eps {
                guard case .string(let full)? = ep["path"] else { continue }
                let path = full.range(of: "/ccapi/").map { String(full[$0.lowerBound...]) } ?? full
                let suffix = path.components(separatedBy: "/ccapi/\(version)/").last ?? path
                endpoints[suffix] = path
            }
        }
    }

    private func ep(_ suffix: String) async throws -> String {
        if endpoints.isEmpty { try await discover() }
        guard let p = endpoints[suffix] else { throw CCAPIError.missingEndpoint(suffix) }
        return p
    }

    // MARK: Settings

    func deviceInfo() async throws -> JSONValue {
        try await json(ep("deviceinformation"))
    }

    func settings() async throws -> [String: CameraSetting] {
        guard case .object(let all) = try await json(ep("shooting/settings")) else { return [:] }
        var out: [String: CameraSetting] = [:]
        for (key, entry) in all {
            out[key] = CameraSetting(key: key, value: entry["value"] ?? .null, ability: entry["ability"])
        }
        return out
    }

    func getSetting(_ key: String) async throws -> JSONValue {
        try await json(ep("shooting/settings/\(key)"))["value"] ?? .null
    }

    func setSetting(_ key: String, _ value: JSONValue) async throws {
        _ = try await json("PUT", ep("shooting/settings/\(key)"), body: ["value": value.foundationValue])
    }

    // MARK: Photos

    private func paths(_ v: JSONValue) -> [String] {
        guard case .array(let a)? = v["path"] else { return [] }
        return a.compactMap { if case .string(let s) = $0 { return s } else { return nil } }
    }

    func latestImagePath() async throws -> String {
        guard let storage = try await paths(json(ep("contents"))).first else {
            throw CCAPIError.noPhotos("No memory card found (or the card is empty).")
        }
        guard let folder = try await paths(json(storage)).sorted().last else {
            throw CCAPIError.noPhotos("The card has no image folders yet. Take a photo first.")
        }
        let pages = (try? await json(folder + "?kind=number"))?["pagenumber"]?.intValue ?? 1
        let files = try await paths(json(folder + (pages > 1 ? "?page=\(pages)" : "")))
        guard let last = files.sorted().last else { throw CCAPIError.noPhotos("Folder \(folder) is empty.") }
        return last
    }

    /// Display-size JPEG (works for RAW too), plus the settings the photo was shot with.
    func latestPhoto() async throws -> Photo {
        let path = try await latestImagePath()
        let isRaw = path.uppercased().hasSuffix(".CR3") || path.uppercased().hasSuffix(".CR2")
        var jpeg: Data
        do { jpeg = try await data("GET", path + "?kind=display") }
        catch where !isRaw { jpeg = try await data("GET", path) }
        var info: [String: JSONValue]?
        if case .object(let o)? = try? await json(path + "?kind=info") { info = o }
        return Photo(path: path, jpeg: jpeg, info: info)
    }
}
