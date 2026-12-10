import SwiftUI

/// 定稿看板时钟：象牙白双框铭牌钟（大号清晰点阵数字 + AM/PM 与星期标）。
struct MacAlarmClockView: View {
    let date: Date
    var compact: Bool = false

    private var comps: DateComponents {
        Calendar.current.dateComponents([.hour, .minute, .second, .weekday], from: date)
    }

    private var weekdayLabel: String {
        let names = ["", "SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]
        let idx = comps.weekday ?? 1
        return (idx >= 0 && idx < names.count) ? names[idx] : ""
    }

    var body: some View {
        let h = comps.hour ?? 0
        let m = comps.minute ?? 0
        let s = comps.second ?? 0
        let colonOpacity: Double = (s % 2 == 0) ? 1.0 : 0.32

        HStack(spacing: compact ? 6 : 16) {
            HStack(spacing: compact ? 1 : 3) {
                Text(String(format: "%02d", h))
                    .foregroundStyle(Theme.ink)
                    .pixelBold(!compact)
                Text(":")
                    .foregroundStyle(Theme.mutedInk)
                    .opacity(colonOpacity)
                Text(String(format: "%02d", m))
                    .foregroundStyle(Theme.ink)
                    .pixelBold(!compact)
                Text(":")
                    .foregroundStyle(Theme.mutedInk)
                    .opacity(colonOpacity)
                Text(String(format: "%02d", s))
                    .foregroundStyle(Theme.vermilion)
                    .pixelBold(!compact)
            }
            .font(PixelAssets.shared.pixelFont(size: compact ? 18 : 54))

            if !compact {
                VStack(alignment: .leading, spacing: 5) {
                    Text(h < 12 ? "AM" : "PM")
                        .font(PixelAssets.shared.pixelFont(size: 16))
                        .pixelBold()
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
                        .background(Theme.ink)
                        .foregroundStyle(.white)
                    Text(weekdayLabel)
                        .font(PixelAssets.shared.pixelFont(size: 16))
                        .foregroundStyle(Theme.cobalt)
                        .pixelBold()
                }
            }
        }
        .padding(.horizontal, compact ? 10 : 26)
        .padding(.vertical, compact ? 5 : 14)
        .background(
            RoundedRectangle(cornerRadius: 5, style: .continuous)
                .fill(Theme.paper)
                .shadow(color: .black.opacity(compact ? 0.14 : 0.22), radius: 0, x: compact ? 1.5 : 4, y: compact ? 1.5 : 4)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 5, style: .continuous)
                .strokeBorder(Theme.border, lineWidth: 1.8)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 3, style: .continuous)
                .strokeBorder(Theme.softBorder.opacity(0.75), lineWidth: 1)
                .padding(4)
        )
    }
}
