import SwiftUI

enum TrafficRankTab: String, CaseIterable, Identifiable {
    case processes = "应用进程"
    case hosts = "目标域名"
    case nodes = "代理节点"

    var id: String { rawValue }
}

/// 原生代理流量统计视图（本机 + 远端 Clash 节点流量、7 日趋势与 Top 榜单）。
struct TrafficView: View {
    @ObservedObject var store: AppStore
    @State private var selectedTab: TrafficRankTab = .processes
    @State private var isLoading: Bool = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                headerBar

                if let report = store.traffic {
                    if !report.warnings.isEmpty {
                        warningsStrip(report.warnings)
                    }

                    // 四项总览数据格（按总/下/上/直连四色清晰区分）
                    HStack(spacing: 14) {
                        metricCard(title: "代理总流量", value: report.totalLabel, color: Theme.vermilion)
                        metricCard(title: "下载流量", value: report.downloadLabel, color: Theme.cobalt)
                        metricCard(title: "上传流量", value: report.uploadLabel, color: Theme.green)
                        metricCard(title: "直连流量", value: report.directLabel, color: Theme.amberInk)
                    }

                    HStack(alignment: .top, spacing: 16) {
                        machinesWindow(report.machines)
                            .frame(maxWidth: .infinity)
                        trendWindow(report)
                            .frame(maxWidth: .infinity)
                    }

                    rankingsWindow(report)
                } else if isLoading {
                    VStack(spacing: 12) {
                        ProgressView().controlSize(.small)
                        Text("正在加载流量统计…")
                            .font(Theme.pixelFont(13))
                            .foregroundStyle(Theme.mutedInk)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 64)
                } else {
                    VStack(spacing: 12) {
                        Text("暂无代理流量数据")
                            .font(Theme.pixelFont(14))
                            .foregroundStyle(Theme.mutedInk)
                        Button("立即加载") {
                            Task { await load(dateIso: nil) }
                        }
                        .buttonStyle(MacButtonStyle(prominent: true))
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 64)
                }
            }
            .padding(24)
            .frame(maxWidth: Theme.contentMaxWidth + 100)
            .frame(maxWidth: .infinity)
        }
        .task {
            if store.traffic == nil {
                await load(dateIso: nil)
            }
        }
    }

    private var headerBar: some View {
        HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text("代理流量")
                    .font(Theme.pixelFont(22))
                    .foregroundStyle(Theme.green)
                    .pixelBold()
                Text(store.traffic.map { "统计日期：\($0.day)" } ?? "本机与远端节点汇总")
                    .font(Theme.pixelFont(11.5))
                    .foregroundStyle(Theme.cobalt)
            }

            Spacer()

            if let report = store.traffic {
                HStack(spacing: 6) {
                    Button("◀ 前一天") {
                        Task { await load(dateIso: report.prevDay) }
                    }
                    .buttonStyle(MacButtonStyle(compact: true))

                    if !report.isToday {
                        Button("今天") {
                            Task { await load(dateIso: nil) }
                        }
                        .buttonStyle(MacButtonStyle(compact: true))
                    }

                    Button("后一天 ▶") {
                        Task { await load(dateIso: report.nextDay) }
                    }
                    .buttonStyle(MacButtonStyle(compact: true))
                    .disabled(report.isToday)
                }
            }

            Button(store.isRefreshingTraffic ? "同步中…" : "同步远端") {
                Task { await store.syncTrafficNow() }
            }
            .buttonStyle(MacButtonStyle(prominent: true, compact: true))
            .disabled(store.isRefreshingTraffic)
        }
    }

    private func warningsStrip(_ warnings: [String]) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(warnings, id: \.self) { warn in
                Text("! \(warn)")
                    .font(Theme.pixelFont(11.5))
                    .foregroundStyle(Theme.warning)
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 4).fill(Color(red: 1.0, green: 0.98, blue: 0.92)))
        .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.warning, lineWidth: 1.2))
    }

    private func metricCard(title: String, value: String, color: Color = Theme.ink) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(Theme.pixelFont(11))
                .foregroundStyle(Theme.mutedInk)
            Text(value)
                .font(Theme.pixelFont(20))
                .foregroundStyle(color)
                .pixelBold()
                .lineLimit(1)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 4, style: .continuous)
                .fill(Theme.paper)
                .shadow(color: .black.opacity(0.14), radius: 0, x: 2, y: 2)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 4, style: .continuous)
                .strokeBorder(Theme.border, lineWidth: 1.4)
        )
    }

    private func machinesWindow(_ machines: [TrafficMachineItem]) -> some View {
        MacWindowBox(title: "各机器流量分布", showCloseBox: false) {
            VStack(alignment: .leading, spacing: 12) {
                if machines.isEmpty {
                    Text("暂无机器数据")
                        .font(Theme.pixelFont(12.5))
                        .foregroundStyle(Theme.mutedInk)
                        .padding(.vertical, 16)
                } else {
                    ForEach(machines) { machine in
                        VStack(alignment: .leading, spacing: 5) {
                            HStack {
                                Text(machine.label)
                                    .font(Theme.pixelFont(13))
                                    .foregroundStyle(Theme.ink)
                                if machine.stale {
                                    Text("缓存")
                                        .font(Theme.pixelFont(10))
                                        .padding(.horizontal, 5)
                                        .padding(.vertical, 1)
                                        .background(Theme.warning.opacity(0.2))
                                        .foregroundStyle(Theme.warning)
                                }
                                Spacer()
                                Text("\(machine.totalLabel) (\(String(format: "%.0f%%", machine.pct)))")
                                    .font(Theme.pixelFont(12))
                                    .foregroundStyle(Theme.mutedInk)
                            }

                            GeometryReader { geo in
                                ZStack(alignment: .leading) {
                                    RoundedRectangle(cornerRadius: 3)
                                        .fill(Theme.windowLight)
                                    RoundedRectangle(cornerRadius: 3)
                                        .fill(machine.available ? Theme.ink : Theme.softBorder)
                                        .frame(width: max(4, geo.size.width * CGFloat(min(100, max(0, machine.pct)) / 100.0)))
                                }
                            }
                            .frame(height: 12)
                            .overlay(RoundedRectangle(cornerRadius: 3).strokeBorder(Theme.border, lineWidth: 1))

                            if !machine.error.isEmpty {
                                Text(machine.error)
                                    .font(Theme.pixelFont(10))
                                    .foregroundStyle(Theme.vermilion)
                                    .lineLimit(1)
                            }
                        }
                    }
                }
            }
            .padding(14)
        }
    }

    private func trendWindow(_ report: TrafficResponse) -> some View {
        let maxTotal = max(1, report.trend7d.map(\.total).max() ?? 1)

        return MacWindowBox(title: "近 7 天趋势（点击日期切换）", showCloseBox: false) {
            HStack(alignment: .bottom, spacing: 10) {
                ForEach(report.trend7d) { pt in
                    let active = pt.day == report.day
                    let ratio = CGFloat(pt.total) / CGFloat(maxTotal)
                    Button {
                        Task { await load(dateIso: pt.day) }
                    } label: {
                        VStack(spacing: 6) {
                            Text(pt.total > 0 ? pt.totalLabel : "0")
                                .font(Theme.pixelFont(9.5))
                                .foregroundStyle(Theme.mutedInk)
                                .lineLimit(1)
                                .minimumScaleFactor(0.75)

                            ZStack(alignment: .bottom) {
                                RoundedRectangle(cornerRadius: 3)
                                    .fill(Theme.windowLight)
                                    .frame(height: 96)
                                RoundedRectangle(cornerRadius: 3)
                                    .fill(active ? Theme.vermilion : Theme.ink)
                                    .frame(height: max(4, 96 * ratio))
                            }
                            .overlay(RoundedRectangle(cornerRadius: 3).strokeBorder(Theme.border, lineWidth: 1))

                            Text(String(pt.day.suffix(5)))
                                .font(Theme.pixelFont(10.5))
                                .foregroundStyle(active ? Theme.vermilion : Theme.ink)
                        }
                        .frame(maxWidth: .infinity)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(14)
        }
    }

    private func rankingsWindow(_ report: TrafficResponse) -> some View {
        let items: [TrafficRankItem] = {
            switch selectedTab {
            case .processes: return report.topProcesses
            case .hosts: return report.topHosts
            case .nodes: return report.topNodes
            }
        }()

        return MacWindowBox(
            title: "流量排行 · \(selectedTab.rawValue)",
            showCloseBox: false,
            headerTrailing: {
                HStack(spacing: 5) {
                    ForEach(TrafficRankTab.allCases) { tab in
                        Button(tab.rawValue) {
                            selectedTab = tab
                        }
                        .buttonStyle(MacButtonStyle(prominent: selectedTab == tab, compact: true))
                    }
                }
            }
        ) {
            if items.isEmpty {
                Text("当天暂无\(selectedTab.rawValue)排行数据")
                    .font(Theme.pixelFont(12.5))
                    .foregroundStyle(Theme.mutedInk)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 28)
            } else {
                VStack(spacing: 8) {
                    ForEach(Array(items.enumerated()), id: \.element.id) { idx, item in
                        HStack(spacing: 12) {
                            Text("\(idx + 1).")
                                .font(Theme.pixelFont(12))
                                .foregroundStyle(Theme.faintInk)
                                .frame(width: 24, alignment: .trailing)

                            Text(item.name)
                                .font(Theme.pixelFont(13))
                                .foregroundStyle(Theme.ink)
                                .lineLimit(1)
                                .frame(minWidth: 180, alignment: .leading)

                            GeometryReader { geo in
                                ZStack(alignment: .leading) {
                                    RoundedRectangle(cornerRadius: 3)
                                        .fill(Theme.windowLight)
                                    RoundedRectangle(cornerRadius: 3)
                                        .fill(idx == 0 ? Theme.vermilion : Theme.ink)
                                        .frame(width: max(3, geo.size.width * CGFloat(min(100, max(0, item.pct)) / 100.0)))
                                }
                            }
                            .frame(height: 11)
                            .overlay(RoundedRectangle(cornerRadius: 3).strokeBorder(Theme.border, lineWidth: 1))

                            Text(item.totalLabel)
                                .font(Theme.pixelFont(12))
                                .foregroundStyle(Theme.ink)
                                .frame(width: 96, alignment: .trailing)

                            Text(String(format: "%.1f%%", item.pct))
                                .font(Theme.pixelFont(11.5))
                                .foregroundStyle(Theme.mutedInk)
                                .frame(width: 56, alignment: .trailing)
                        }
                        .padding(.horizontal, 8)
                        .padding(.vertical, 6)
                        .background(RoundedRectangle(cornerRadius: 4).fill(Theme.paper))
                        .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.softBorder, lineWidth: 1))
                    }
                }
                .padding(14)
            }
        }
    }

    private func load(dateIso: String?) async {
        isLoading = true
        defer { isLoading = false }
        await store.refreshTraffic(dateIso: dateIso)
    }
}
