package net.analyse.bench.probe;

import com.destroystokyo.paper.event.server.ServerTickEndEvent;
import org.bukkit.Bukkit;
import org.bukkit.command.Command;
import org.bukkit.command.CommandSender;
import org.bukkit.event.EventHandler;
import org.bukkit.event.EventPriority;
import org.bukkit.event.Listener;
import org.bukkit.event.server.PluginEnableEvent;
import org.bukkit.event.server.ServerLoadEvent;
import org.bukkit.plugin.java.JavaPlugin;

import java.io.BufferedWriter;
import java.io.IOException;
import java.lang.management.GarbageCollectorMXBean;
import java.lang.management.ManagementFactory;
import java.lang.management.MemoryMXBean;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Benchmark probe. Installed in every run (baseline included) so its own
 * overhead cancels out. Writes plain CSV/TSV files under plugins/BenchProbe/out:
 *
 *  - enable.tsv    : epoch ms at which each plugin finished enabling, plus server load
 *  - samples.csv   : one row per second (heap, allocation, CPU, GC, players)
 *  - ticks.csv     : one row per server tick (duration from Paper's ServerTickEndEvent)
 *  - threads-*.csv : per-thread CPU and allocation snapshots (by thread name)
 *  - gc.tsv        : heap used after an explicit full GC, per label
 *
 * Controlled over RCON: /probe phase <name>, /probe snapshot <label>,
 * /probe gc <label>, /probe flush.
 */
public final class BenchProbe extends JavaPlugin implements Listener {
    private static final long LOAD_NANOS = System.nanoTime();
    private static final long LOAD_EPOCH = System.currentTimeMillis();

    private Path out;
    private volatile String phase = "startup";
    private Thread mainThread;
    private final com.sun.management.ThreadMXBean threads =
            (com.sun.management.ThreadMXBean) ManagementFactory.getThreadMXBean();
    private final com.sun.management.OperatingSystemMXBean os =
            (com.sun.management.OperatingSystemMXBean) ManagementFactory.getOperatingSystemMXBean();
    private final MemoryMXBean memory = ManagementFactory.getMemoryMXBean();

    private final StringBuilder tickBuf = new StringBuilder(1 << 20);
    private final Object tickLock = new Object();
    private volatile int ticksThisSecond = 0;
    private volatile double tickMsThisSecond = 0;

    private BufferedWriter samples;
    private Thread sampler;
    private volatile boolean running = true;

    @Override
    public void onLoad() {
        out = getDataFolder().toPath().resolve("out");
        try {
            Files.createDirectories(out);
            append("enable.tsv", "probe_onload\t" + LOAD_EPOCH + "\t" + LOAD_NANOS + "\n");
        } catch (IOException e) {
            throw new RuntimeException(e);
        }
    }

    @Override
    public void onEnable() {
        mainThread = Thread.currentThread();
        threads.setThreadCpuTimeEnabled(true);
        threads.setThreadAllocatedMemoryEnabled(true);
        recordEnable(getName());
        getServer().getPluginManager().registerEvents(this, this);
        try {
            samples = Files.newBufferedWriter(out.resolve("samples.csv"), StandardCharsets.UTF_8);
            samples.write("epoch_ms,phase,players,heap_used,heap_committed,alloc_total,proc_cpu_ns,main_cpu_ns,"
                    + "gc_count,gc_ms,threads,ticks,tick_ms_sum\n");
            Files.writeString(out.resolve("ticks.csv"), "epoch_ms,phase,tick_ms\n", StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new RuntimeException(e);
        }
        sampler = new Thread(this::sampleLoop, "BenchProbe-Sampler");
        sampler.setDaemon(true);
        sampler.start();
    }

    @Override
    public void onDisable() {
        running = false;
        flushTicks();
        try {
            if (samples != null) samples.close();
        } catch (IOException ignored) {
        }
    }

    // ---- enable timing ------------------------------------------------------

    @EventHandler(priority = EventPriority.MONITOR)
    public void onPluginEnable(PluginEnableEvent e) {
        if (e.getPlugin() != this) recordEnable(e.getPlugin().getName());
    }

    @EventHandler(priority = EventPriority.MONITOR)
    public void onServerLoad(ServerLoadEvent e) {
        recordEnable("server_load_" + e.getType().name().toLowerCase(Locale.ROOT));
    }

    private void recordEnable(String name) {
        try {
            append("enable.tsv", name + "\t" + System.currentTimeMillis() + "\t" + System.nanoTime() + "\n");
        } catch (IOException ignored) {
        }
    }

    // ---- ticks --------------------------------------------------------------

    @EventHandler(priority = EventPriority.MONITOR)
    public void onTickEnd(ServerTickEndEvent e) {
        double ms = e.getTickDuration();
        ticksThisSecond++;
        tickMsThisSecond += ms;
        synchronized (tickLock) {
            tickBuf.append(System.currentTimeMillis()).append(',').append(phase).append(',')
                    .append(String.format(Locale.ROOT, "%.3f", ms)).append('\n');
            if (tickBuf.length() > (1 << 19)) flushTicksLocked();
        }
    }

    private void flushTicks() {
        synchronized (tickLock) {
            flushTicksLocked();
        }
    }

    private void flushTicksLocked() {
        if (tickBuf.isEmpty()) return;
        try {
            Files.writeString(out.resolve("ticks.csv"), tickBuf, StandardCharsets.UTF_8, StandardOpenOption.APPEND);
        } catch (IOException ignored) {
        }
        tickBuf.setLength(0);
    }

    // ---- per-second samples -------------------------------------------------

    private void sampleLoop() {
        long next = System.currentTimeMillis();
        while (running) {
            next += 1000;
            try {
                long sleep = next - System.currentTimeMillis();
                if (sleep > 0) Thread.sleep(sleep);
            } catch (InterruptedException e) {
                return;
            }
            try {
                writeSample();
            } catch (Throwable ignored) {
            }
        }
    }

    private void writeSample() throws IOException {
        int ticks = ticksThisSecond;
        double tickMs = tickMsThisSecond;
        ticksThisSecond = 0;
        tickMsThisSecond = 0;
        long gcCount = 0, gcMs = 0;
        for (GarbageCollectorMXBean gc : ManagementFactory.getGarbageCollectorMXBeans()) {
            gcCount += Math.max(0, gc.getCollectionCount());
            gcMs += Math.max(0, gc.getCollectionTime());
        }
        var heap = memory.getHeapMemoryUsage();
        long mainCpu = mainThread == null ? -1 : threads.getThreadCpuTime(mainThread.threadId());
        String row = System.currentTimeMillis() + "," + phase + "," + Bukkit.getOnlinePlayers().size() + ","
                + heap.getUsed() + "," + heap.getCommitted() + "," + threads.getTotalThreadAllocatedBytes() + ","
                + os.getProcessCpuTime() + "," + mainCpu + "," + gcCount + "," + gcMs + ","
                + threads.getThreadCount() + "," + ticks + "," + String.format(Locale.ROOT, "%.3f", tickMs) + "\n";
        synchronized (this) {
            samples.write(row);
            samples.flush();
        }
    }

    // ---- control ------------------------------------------------------------

    @Override
    public boolean onCommand(CommandSender sender, Command command, String label, String[] args) {
        if (args.length == 0) return false;
        String arg = args.length > 1 ? args[1].replaceAll("[^A-Za-z0-9_.-]", "_") : "x";
        switch (args[0]) {
            case "phase" -> {
                flushTicks();
                phase = arg;
                sender.sendMessage("probe phase=" + phase);
            }
            case "snapshot" -> {
                try {
                    snapshotThreads(arg);
                    sender.sendMessage("probe snapshot " + arg);
                } catch (IOException e) {
                    sender.sendMessage("probe snapshot failed: " + e.getMessage());
                }
            }
            case "gc" -> {
                System.gc();
                System.gc();
                long used = memory.getHeapMemoryUsage().getUsed();
                try {
                    append("gc.tsv", arg + "\t" + System.currentTimeMillis() + "\t" + used + "\n");
                } catch (IOException ignored) {
                }
                sender.sendMessage("probe gc " + arg + " used=" + used);
            }
            case "flush" -> {
                flushTicks();
                sender.sendMessage("probe flushed");
            }
            default -> {
                return false;
            }
        }
        return true;
    }

    private void snapshotThreads(String label) throws IOException {
        long[] ids = threads.getAllThreadIds();
        long[] alloc = threads.getThreadAllocatedBytes(ids);
        var infos = threads.getThreadInfo(ids);
        List<String> rows = new ArrayList<>();
        rows.add("thread_id,name,cpu_ns,alloc_bytes");
        for (int i = 0; i < ids.length; i++) {
            if (infos[i] == null) continue;
            String name = infos[i].getThreadName().replace(',', ' ').replace('"', ' ');
            rows.add(ids[i] + ",\"" + name + "\"," + threads.getThreadCpuTime(ids[i]) + "," + alloc[i]);
        }
        Files.write(out.resolve("threads-" + label + ".csv"), rows, StandardCharsets.UTF_8);
    }

    private synchronized void append(String file, String line) throws IOException {
        Files.writeString(out.resolve(file), line, StandardCharsets.UTF_8,
                StandardOpenOption.CREATE, StandardOpenOption.APPEND);
    }
}
