# Boot Sparse Importance Summary

- history_path: /home/zjz/runtime_config/data/experiments/boot_sparse/history.json
- baseline_path: /home/zjz/runtime_config/data/experiments/default/default.json
- num_success_trials: 936
- num_params: 195
- num_features: 454

## syscall_ops_sec

- direction: higher
- baseline_mean: 729.9883
- baseline_ci95: [701.3725, 758.6041]
- regression_oob_score: 0.1929
- bad_detection_enabled: True

### Top Parameters

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | relax_domain_level | 0.0140086 | 0.00602435 | 0.00798426 | 109 | 0.2026 | 2.8% | 11.9% | ########## |
| 2 | dfltcc | 0.0110821 | 0.0110821 | 0 | 39 | -0.8312 | 43.6% | 0.0% | ######## |
| 3 | gart_fix_e820 | 0.00799214 | 0.00525406 | 0.00273808 | 22 | -0.8753 | 59.1% | 0.0% | ###### |
| 4 | pata_legacy.opti82c611a | 0.00682534 | 0.00362832 | 0.00319702 | 35 | -0.6838 | 45.7% | 0.0% | ##### |
| 5 | rcupdate.rcu_task_collapse_lim | 0.00593722 | 0.00333868 | 0.00259854 | 33 | -0.7752 | 39.4% | 0.0% | #### |

### Top Enum Values

| # | parameter | value | importance | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | gart_fix_e820 | off | 0.00273808 | 22 | -0.8753 | 59.1% | 0.0% | ########## |

### Top Bad Signals By Parameter

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | gart_fix_e820 | 0.00159417 | 0.00108538 | 0.000508791 | 22 | -0.8753 | 59.1% | 0.0% | ########## |
| 2 | pata_legacy.opti82c611a | 0.000599856 | -0.000496375 | 0.00109623 | 35 | -0.6838 | 45.7% | 0.0% | #### |
| 3 | pata_legacy.ht6560a | 0.000564249 | 0.000564249 | 0 | 35 | -0.6157 | 40.0% | 0.0% | #### |
| 4 | sunrpc.max_resvport | 0.000447259 | 0 | 0.000447259 | 39 | -0.5712 | 38.5% | 0.0% | ### |
| 5 | nfs.enable_ino64 | 0.00020096 | 0 | 0.00020096 | 23 | -0.6742 | 47.8% | 0.0% | # |

### Top Bad Signals By Enum Value

| # | parameter | value | importance | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | gart_fix_e820 | off | 0.000508791 | 22 | -0.8753 | 59.1% | 0.0% | ########## |
| 2 | nfs.enable_ino64 | 0 | 0.00020096 | 23 | -0.6742 | 47.8% | 0.0% | #### |
| 3 | iommu.forcedac | 1 | 0.000182649 | 25 | -0.6578 | 48.0% | 0.0% | #### |

## ctx_switch_ops_sec

- direction: higher
- baseline_mean: 85,363.30
- baseline_ci95: [80,131.24, 90,595.36]
- regression_oob_score: 0.3089
- bad_detection_enabled: True

### Top Parameters

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | cpuidle.off=1 | 0.292612 | 0.292612 | 0 | 104 | -2.5678 | 99.0% | 0.0% | ########## |
| 2 | spectre_v2_user | 0.0395402 | 0.0203888 | 0.0191514 | 35 | 1.2495 | 14.3% | 40.0% | # |
| 3 | nohz | 0.0356134 | 0.0257836 | 0.0098298 | 21 | -2.1464 | 85.7% | 9.5% | # |
| 4 | skew_tick | 0.0164987 | 0.00964662 | 0.00685209 | 28 | -1.2851 | 67.9% | 3.6% | # |
| 5 | nfs.max_session_cb_slots | 0.00352938 | 0 | 0.00352938 | 149 | 0.2317 | 9.4% | 17.4% | # |

### Top Enum Values

| # | parameter | value | importance | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | spectre_v2_user | prctl,ibpb | 0.0191514 | 9 | 3.6582 | 0.0% | 88.9% | ########## |
| 2 | nohz | off | 0.0098298 | 21 | -2.1464 | 85.7% | 9.5% | ##### |
| 3 | skew_tick | 1 | 0.00685209 | 28 | -1.2851 | 67.9% | 3.6% | #### |
| 4 | vsyscall | none | 0.00149758 | 12 | 0.6555 | 16.7% | 16.7% | # |

### Top Bad Signals By Parameter

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | cpuidle.off=1 | 0.166671 | 0.166671 | 0 | 104 | -2.5678 | 99.0% | 0.0% | ########## |
| 2 | dfltcc | 0.00181238 | 0.00181238 | 0 | 39 | -0.6333 | 33.3% | 5.1% | # |
| 3 | nohz | 0.000614665 | 0.00216183 | -0.00154717 | 21 | -2.1464 | 85.7% | 9.5% | # |
| 4 | hugetlb_free_vmemmap | 0.000427697 | 0.000427697 | 0 | 93 | 0.1283 | 9.7% | 14.0% | # |
| 5 | vmalloc=nn[KMG] | 0.000427697 | 0 | 0.000427697 | 150 | 0.2051 | 12.0% | 20.7% | # |

### Top Bad Signals By Enum Value

_No data._

## page_fault_ops_sec

- direction: higher
- baseline_mean: 6,464.11
- baseline_ci95: [6,202.13, 6,726.09]
- regression_oob_score: 0.2945
- bad_detection_enabled: True

### Top Parameters

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | relax_domain_level | 0.0440166 | 0.0158845 | 0.0281321 | 109 | 0.4825 | 6.4% | 33.0% | ########## |
| 2 | spectre_v2 | 0.0218181 | 0.0218181 | 0 | 34 | -2.5674 | 73.5% | 0.0% | ##### |
| 3 | rcuscale.kfree_mult | 0.0132977 | 0.00889501 | 0.00440269 | 42 | -1.5475 | 73.8% | 2.4% | ### |
| 4 | iommu.forcedac | 0.0113679 | 0.00451582 | 0.00685206 | 25 | -1.7933 | 72.0% | 0.0% | ### |
| 5 | xen.balloon_boot_timeout | 0.00943671 | 0.00484411 | 0.0045926 | 35 | -1.7949 | 82.9% | 0.0% | ## |

### Top Enum Values

| # | parameter | value | importance | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | iommu.forcedac | 1 | 0.00685206 | 25 | -1.7933 | 72.0% | 0.0% | ########## |
| 2 | page_poison | on | 0.00368114 | 23 | -1.7880 | 91.3% | 0.0% | ##### |
| 3 | fw_devlink.sync_state | timeout | 0.00345958 | 25 | -1.7363 | 60.0% | 0.0% | ##### |

### Top Bad Signals By Parameter

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | usbhid.mousepoll | 0.00221094 | 0.00144786 | 0.000763085 | 133 | 0.1143 | 6.8% | 18.0% | ########## |
| 2 | rcuscale.holdoff | 0.00216824 | -0.000164507 | 0.00233275 | 144 | 0.07486 | 9.7% | 13.2% | ########## |
| 3 | s390_iommu_aperture | 0.00102204 | 0.00102204 | 0 | 41 | -1.4674 | 73.2% | 4.9% | ##### |
| 4 | grcan.rxsize | 0.000882298 | 0.000882298 | 0 | 36 | -1.6071 | 72.2% | 2.8% | #### |
| 5 | smt | 0.000728173 | 0.000414155 | 0.000314018 | 145 | 0.06098 | 9.7% | 15.9% | ### |

### Top Bad Signals By Enum Value

_No data._

## mmap_ops_sec

- direction: higher
- baseline_mean: 7.1433
- baseline_ci95: [6.7989, 7.4878]
- regression_oob_score: 0.2365
- bad_detection_enabled: True

### Top Parameters

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | page_poison | 0.0158277 | 0.00800777 | 0.00781996 | 23 | -1.4030 | 73.9% | 0.0% | ########## |
| 2 | spectre_v2_user | 0.00977144 | 0.00977144 | 0 | 35 | -1.1614 | 51.4% | 2.9% | ###### |
| 3 | preempt | 0.00880683 | 0 | 0.00880683 | 30 | 0.261 | 26.7% | 30.0% | ###### |
| 4 | cpu_init_udelay | 0.0084321 | 0.00270741 | 0.00572469 | 41 | -0.8534 | 46.3% | 7.3% | ##### |
| 5 | rcutree.jiffies_till_first_fqs | 0.00809971 | 0.00562744 | 0.00247227 | 37 | -0.8226 | 51.4% | 5.4% | ##### |

### Top Enum Values

| # | parameter | value | importance | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | preempt | none | 0.00880683 | 12 | 1.9705 | 0.0% | 75.0% | ########## |
| 2 | page_poison | on | 0.00781996 | 23 | -1.4030 | 73.9% | 0.0% | ######### |
| 3 | skew_tick | 1 | 0.0026366 | 28 | -0.8688 | 50.0% | 3.6% | ### |
| 4 | topology | off | 0.00131968 | 26 | -0.8189 | 42.3% | 3.8% | # |
| 5 | grcan.enable0 | 1 | 0.00113561 | 29 | -0.8333 | 44.8% | 3.4% | # |

### Top Bad Signals By Parameter

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | rcutree.jiffies_till_first_fqs | 0.000599132 | 0.000599132 | 0 | 37 | -0.8226 | 51.4% | 5.4% | ########## |
| 2 | io_delay | 0.000438652 | 0.000438652 | 0 | 32 | -0.4694 | 43.8% | 12.5% | ####### |

### Top Bad Signals By Enum Value

_No data._

## sched_contention_sec

- direction: lower
- baseline_mean: 1.4816
- baseline_ci95: [0.5096, 2.4535]
- regression_oob_score: 0.1076
- bad_detection_enabled: False

### Top Parameters

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | rcutree.jiffies_till_first_fqs | 0.0113667 | 0.00536212 | 0.00600457 | 37 | 0.436 | 0.0% | 0.0% | ########## |
| 2 | rcuscale.kfree_mult | 0.0109187 | 0.007245 | 0.00367367 | 42 | 0.479 | 0.0% | 0.0% | ########## |
| 3 | pata_legacy.opti82c46x | 0.00786853 | 0.00477953 | 0.003089 | 38 | 0.4676 | 0.0% | 0.0% | ####### |
| 4 | stack_guard_gap | 0.00703456 | 0 | 0.00703456 | 34 | 0.4544 | 0.0% | 0.0% | ###### |
| 5 | spectre_v2_user | 0.00626307 | 0.00626307 | 0 | 35 | 0.4053 | 0.0% | 0.0% | ###### |

### Top Enum Values

| # | parameter | value | importance | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | topology | off | 0.00125156 | 26 | 0.4334 | 0.0% | 0.0% | ########## |

### Top Bad Signals By Parameter

_No data._

### Top Bad Signals By Enum Value

_No data._

## tcp_loopback_p99_usec

- direction: lower
- baseline_mean: 3.5125
- baseline_ci95: [3.1019, 3.9231]
- regression_oob_score: 0.0452
- bad_detection_enabled: True

### Top Parameters

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | cpuidle.off=1 | 0.0283804 | 0.0283804 | 0 | 104 | -1.7950 | 67.3% | 1.0% | ########## |
| 2 | nohz | 0.0235445 | 0.0153917 | 0.0081528 | 21 | -4.0263 | 85.7% | 0.0% | ######## |
| 3 | rcutree.jiffies_till_first_fqs | 0.0103925 | 0.00447732 | 0.00591517 | 37 | -0.7035 | 32.4% | 40.5% | #### |
| 4 | intel_pstate | 0.00875206 | 0.00875206 | 0 | 34 | -2.7896 | 64.7% | 11.8% | ### |
| 5 | accept_memory | 0.00514162 | 0.00334317 | 0.00179845 | 26 | -3.0637 | 61.5% | 15.4% | ## |

### Top Enum Values

| # | parameter | value | importance | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | nohz | off | 0.0081528 | 21 | -4.0263 | 85.7% | 0.0% | ########## |
| 2 | accept_memory | eager | 0.00179845 | 26 | -3.0637 | 61.5% | 15.4% | ## |
| 3 | mem_sleep_default | deep | 0.00167937 | 22 | -3.2733 | 77.3% | 4.5% | ## |
| 4 | nfs.nfs4_disable_idmapping | 0 | 0.00157478 | 29 | -2.4352 | 65.5% | 6.9% | ## |
| 5 | highres | off | 0.000489493 | 22 | -2.3062 | 59.1% | 9.1% | # |

### Top Bad Signals By Parameter

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | cpuidle.off=1 | 0.0158204 | 0.0158204 | 0 | 104 | -1.7950 | 67.3% | 1.0% | ########## |
| 2 | intel_pstate | 0.00169347 | 0.00169347 | 0 | 34 | -2.7896 | 64.7% | 11.8% | # |
| 3 | rcutree.gp_preinit_delay | 0.00132977 | 0 | 0.00132977 | 138 | -0.4536 | 21.7% | 10.1% | # |
| 4 | nohz | 0.000992398 | 0.000765076 | 0.000227322 | 21 | -4.0263 | 85.7% | 0.0% | # |
| 5 | slub_min_order | 0.000984755 | -7.72442e-05 | 0.001062 | 36 | -3.0391 | 66.7% | 8.3% | # |

### Top Bad Signals By Enum Value

| # | parameter | value | importance | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | nohz | off | 0.000227322 | 21 | -4.0263 | 85.7% | 0.0% | ########## |

## vfs_shm_p99_ns

- direction: lower
- baseline_mean: 3,670.67
- baseline_ci95: [3,396.94, 3,944.39]
- regression_oob_score: 0.2143
- bad_detection_enabled: True

### Top Parameters

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | cpuidle.off=1 | 0.0204954 | 0.0204954 | 0 | 104 | -1.9081 | 75.0% | 1.0% | ########## |
| 2 | dfltcc | 0.0157162 | 0.0157162 | 0 | 39 | -3.8647 | 92.3% | 0.0% | ######## |
| 3 | cpu_init_udelay | 0.00997398 | 0.00499426 | 0.00497971 | 41 | -3.9518 | 90.2% | 0.0% | ##### |
| 4 | page_poison | 0.00964058 | 0.00628467 | 0.00335591 | 23 | -3.8866 | 91.3% | 0.0% | ##### |
| 5 | nohz | 0.00812789 | 0.00584674 | 0.00228116 | 21 | -3.6218 | 95.2% | 0.0% | #### |

### Top Enum Values

| # | parameter | value | importance | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | page_poison | on | 0.00335591 | 23 | -3.8866 | 91.3% | 0.0% | ########## |
| 2 | disable_ipv6 | 1 | 0.00239071 | 25 | -3.7362 | 100.0% | 0.0% | ####### |
| 3 | nohz | off | 0.00228116 | 21 | -3.6218 | 95.2% | 0.0% | ####### |
| 4 | topology | off | 0.00072637 | 26 | -3.1550 | 92.3% | 0.0% | ## |

### Top Bad Signals By Parameter

| # | parameter | importance | active | value | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | cpuidle.off=1 | 0.0352341 | 0.0352341 | 0 | 104 | -1.9081 | 75.0% | 1.0% | ########## |
| 2 | nfs.delay_retrans | 0.00484228 | 0 | 0.00484228 | 132 | -0.6687 | 31.8% | 6.1% | # |
| 3 | kvm-amd.nested | 0.00115465 | 0.00115465 | 0 | 27 | -3.1395 | 96.3% | 0.0% | # |
| 4 | grcan.enable1 | 0.000639657 | 0.000639657 | 0 | 28 | -3.5377 | 92.9% | 0.0% | # |
| 5 | acpi_apic_instance | 0.000549946 | 0.000549946 | 0 | 25 | -2.9351 | 88.0% | 0.0% | # |

### Top Bad Signals By Enum Value

| # | parameter | value | importance | samples | mean_z | bad | good | bar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | writecombine | on | 0.000265294 | 27 | -3.2317 | 92.6% | 0.0% | ########## |
