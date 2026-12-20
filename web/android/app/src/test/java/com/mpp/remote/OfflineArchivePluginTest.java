package com.mpp.remote;

import static org.junit.Assert.assertThrows;
import static org.junit.Assert.assertTrue;

import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

import java.io.File;
import java.io.IOException;
import java.util.concurrent.Callable;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

public class OfflineArchivePluginTest {
    @Rule
    public TemporaryFolder temporaryFolder = new TemporaryFolder();

    @Test
    public void ensureDirectoryAllowsConcurrentCreation() throws Exception {
        File directory = new File(temporaryFolder.getRoot(), "archive/images");
        CyclicBarrier start = new CyclicBarrier(2);
        Callable<Void> create = () -> {
            start.await(5, TimeUnit.SECONDS);
            OfflineArchivePlugin.ensureDirectory(directory, "无法创建离线目录");
            return null;
        };
        ExecutorService executor = Executors.newSingleThreadExecutor();
        try {
            Future<Void> other = executor.submit(create);
            create.call();
            other.get(5, TimeUnit.SECONDS);
            assertTrue(directory.isDirectory());
        } finally {
            executor.shutdownNow();
        }
    }

    @Test
    public void directoryCreationPreservesAnExistingFile() throws Exception {
        File existing = temporaryFolder.newFile("archive");
        assertThrows(IOException.class, () -> OfflineArchivePlugin.ensureDirectory(existing, "目录冲突"));
        assertTrue(existing.isFile());
    }
}
