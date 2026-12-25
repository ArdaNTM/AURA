import SwiftUI
import UIKit

// The app playground normally puts its asset catalog in the main bundle.
enum AuraArtwork {
    static let bundle: Bundle = {
        if UIImage(named: "Halo") != nil { return .main }
        let urls = Bundle.main.urls(forResourcesWithExtension: "bundle", subdirectory: nil) ?? []
        for url in urls {
            if let resources = Bundle(url: url), UIImage(named: "Halo", in: resources, compatibleWith: nil) != nil {
                return resources
            }
        }
        return .main
    }()
}

struct AuraMark: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path()
        func pt(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            CGPoint(x: rect.minX + x * rect.width / 100, y: rect.minY + y * rect.height / 100)
        }
        p.move(to: pt(4,88))
        p.addLine(to: pt(42,15))
        p.addQuadCurve(to: pt(58,15), control: pt(50,1))
        p.addLine(to: pt(96,88))
        p.addQuadCurve(to: pt(73,76), control: pt(80,89))
        p.addLine(to: pt(50,31))
        p.addLine(to: pt(29,73))
        p.addQuadCurve(to: pt(4,88), control: pt(21,89))
        p.closeSubpath()
        p.move(to: pt(32,87))
        p.addQuadCurve(to: pt(73,62), control: pt(46,62))
        p.addQuadCurve(to: pt(45,87), control: pt(49,67))
        p.closeSubpath()
        return p
    }
}

struct Brand: View {
    @Environment(\.colorScheme) private var scheme
    let size: CGFloat
    var body: some View {
        let stops: [Color] = scheme == .dark
            ? [Color(red: 0.70, green: 0.92, blue: 1), .white, Color(red: 0.76, green: 0.70, blue: 1)]
            : [.blue, .indigo, .purple]
        AuraMark().fill(LinearGradient(colors: stops, startPoint: .topLeading, endPoint: .bottomTrailing))
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }
}

enum MotionPhase: Equatable {
    case calm, hearing, waiting, reading
    var tempo: Double {
        switch self {
        case .calm: return 0.48
        case .hearing: return 4.8
        case .waiting: return 1.65
        case .reading: return 3.2
        }
    }
}

struct Orbit: View {
    let diameter: CGFloat
    let phase: MotionPhase
    @Environment(\.accessibilityReduceMotion) private var reduce
    @Environment(\.scenePhase) private var scene
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let still = reduce || scene != .active
        TimelineView(.animation(minimumInterval: phase == .calm ? 1/15.0 : 1/30.0, paused: still)) { tick in
            let time = still ? 0.0 : tick.date.timeIntervalSinceReferenceDate
            let pulse = sin(time * phase.tempo)
            let amount: Double = phase == .calm ? 0.015 : 0.055
            ZStack {
                Circle()
                    .fill(RadialGradient(colors: [Color.indigo.opacity(0.26), Color.purple.opacity(0.10), .clear],
                                         center: .center, startRadius: 0, endRadius: diameter * 0.5))
                    .scaleEffect(1.7)
                Image("Halo", bundle: AuraArtwork.bundle)
                    .resizable().scaledToFit()
                    .saturation(scheme == .dark ? 1 : 1.2)
                    .scaleEffect(CGFloat(1 + pulse * amount))
                    .rotationEffect(.degrees(phase == .waiting ? (time.truncatingRemainder(dividingBy: 9) * 40) : pulse * 6))
                if phase == .hearing || phase == .reading {
                    HStack(spacing: diameter * 0.023) {
                        ForEach(0..<5, id: \.self) { i in
                            let amplitude = 0.05 + 0.125 * abs(sin(time * 5 + Double(i) * 2))
                            Capsule().frame(width: diameter * 0.024, height: diameter * CGFloat(amplitude))
                        }
                    }
                    .foregroundStyle(.primary)
                } else {
                    Brand(size: diameter * 0.28)
                        .shadow(color: .indigo.opacity(0.45), radius: 12)
                }
            }
        }
        .frame(width: diameter, height: diameter)
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}
