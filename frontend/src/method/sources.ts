// The works the knowledge base and the planning priors cite, as
// backend/knowledge/sources.md lists them after the citation check of
// ai-trainer-ops#373 (priors: ai-trainer-ops#384). The frontend image is built
// from frontend/ alone, so the list is copied here; MethodPage.test.tsx checks
// that every DOI in sources.md is on the page.

export type Source = {
  group: string
  citation: string
  doi?: string
  isbn?: string
}

export const SOURCES: readonly Source[] = [
  {
    group: 'Critical Power and Power-Duration Model',
    citation:
      'Burnley M, Doust JH, Vanhatalo A (2006). A 3-min all-out test to determine peak oxygen uptake and the maximal steady state. Medicine & Science in Sports & Exercise, 38(11), 1995–2003.',
    doi: '10.1249/01.mss.0000232024.06114.a6',
  },
  {
    group: 'Critical Power and Power-Duration Model',
    citation:
      "Jones AM, Vanhatalo A (2017). The 'Critical Power' concept: applications to sports performance with a focus on intermittent high-intensity exercise. Sports Medicine, 47(Suppl 1), 65–78.",
    doi: '10.1007/s40279-017-0688-0',
  },
  {
    group: 'Critical Power and Power-Duration Model',
    citation: 'Monod H, Scherrer J (1965). The work capacity of a synergic muscular group. Ergonomics, 8(3), 329–338.',
    doi: '10.1080/00140136508930810',
  },
  {
    group: 'Critical Power and Power-Duration Model',
    citation:
      'Skiba PF, Chidnok W, Vanhatalo A, Jones AM (2012). Modeling the expenditure and reconstitution of work capacity above critical power. Medicine & Science in Sports & Exercise, 44(8), 1526–1532.',
    doi: '10.1249/MSS.0b013e3182517a80',
  },
  {
    group: 'Critical Power and Power-Duration Model',
    citation:
      'Vanhatalo A, Doust JH, Burnley M (2007). Determination of critical power using a 3-min all-out cycling test. Medicine & Science in Sports & Exercise, 39(3), 548–555.',
    doi: '10.1249/mss.0b013e31802dd3e6',
  },
  {
    group: 'Heat and Altitude Adaptation',
    citation:
      'Lorenzo S, Halliwill JR, Sawka MN, Minson CT (2010). Heat acclimation improves exercise performance. Journal of Applied Physiology, 109(4), 1140–1147.',
    doi: '10.1152/japplphysiol.00495.2010',
  },
  {
    group: 'Heat and Altitude Adaptation',
    citation:
      'Périard JD, Racinais S, Sawka MN (2015). Adaptations and mechanisms of human heat acclimation: applications for competitive athletes and sports. Scandinavian Journal of Medicine & Science in Sports, 25(Suppl 1), 20–38.',
    doi: '10.1111/sms.12408',
  },
  {
    group: 'Heat and Altitude Adaptation',
    citation:
      'Robach P, Schmitt L, Brugniaux JV, et al. (2006). Living high-training low: effect on erythropoiesis and maximal aerobic performance in elite Nordic skiers. European Journal of Applied Physiology, 97(6), 695–705.',
    doi: '10.1007/s00421-006-0240-7',
  },
  {
    group: 'Heat and Altitude Adaptation',
    citation:
      'Scoon GS, Hopkins WG, Mayhew S, Cotter JD (2007). Effect of post-exercise sauna bathing on the endurance performance of competitive male runners. Journal of Science and Medicine in Sport, 10(4), 259–262.',
    doi: '10.1016/j.jsams.2006.06.009',
  },
  {
    group: 'Heat and Altitude Adaptation',
    citation:
      'Wilber RL (2007). Live high + train low: thinking in terms of an optimal hypoxic dose. International Journal of Sports Physiology and Performance, 2(3), 223–238.',
    doi: '10.1123/ijspp.2.3.223',
  },
  {
    group: 'HRV-Guided Training',
    citation:
      'Buchheit M (2014). Monitoring training status with HR measures: do all roads lead to Rome? Frontiers in Physiology, 5:73.',
    doi: '10.3389/fphys.2014.00073',
  },
  {
    group: 'HRV-Guided Training',
    citation:
      'Kiviniemi AM, Hautala AJ, Kinnunen H, Nissilä J, Virtanen P, Karjalainen J, Tulppo MP (2010). Daily exercise prescription on the basis of HR variability among men and women. Medicine & Science in Sports & Exercise, 42(7), 1355–1363.',
    doi: '10.1249/MSS.0b013e3181cd5f39',
  },
  {
    group: 'HRV-Guided Training',
    citation:
      'Kiviniemi AM, Hautala AJ, Kinnunen H, Tulppo MP (2007). Endurance training guided individually by daily heart rate variability measurements. European Journal of Applied Physiology, 101(6), 743–751.',
    doi: '10.1007/s00421-007-0552-2',
  },
  {
    group: 'HRV-Guided Training',
    citation:
      'Plews DJ, Laursen PB, Kilding AE, Buchheit M (2012). Heart rate variability in elite triathletes, is variation in variability the key to effective training? A case comparison. European Journal of Applied Physiology, 112(11), 3729–3741.',
    doi: '10.1007/s00421-012-2354-4',
  },
  {
    group: 'HRV-Guided Training',
    citation:
      'Plews DJ, Laursen PB, Kilding AE, Buchheit M (2013). Evaluating training adaptation with heart-rate measures: a methodological comparison. International Journal of Sports Physiology and Performance, 8(6), 688–691.',
    doi: '10.1123/ijspp.8.6.688',
  },
  {
    group: 'HRV-Guided Training',
    citation:
      'Plews DJ, Laursen PB, Stanley J, Kilding AE, Buchheit M (2013). Training adaptation and heart rate variability in elite endurance athletes: opening the door to effective monitoring. Sports Medicine, 43(9), 773–781.',
    doi: '10.1007/s40279-013-0071-8',
  },
  {
    group: 'HIIT and VO2max Development',
    citation:
      'Daussin FN, Ponsot E, Dufour SP, et al. (2007). Improvement of VO2max by cardiac output and oxygen extraction adaptation during intermittent versus continuous endurance training. European Journal of Applied Physiology, 101(3), 377–383.',
    doi: '10.1007/s00421-007-0499-3',
  },
  {
    group: 'HIIT and VO2max Development',
    citation:
      'Daussin FN, Zoll J, Dufour SP, et al. (2008). Effect of interval versus continuous training on cardiorespiratory and mitochondrial functions: relationship to aerobic performance improvements in sedentary subjects. American Journal of Physiology – Regulatory, Integrative and Comparative Physiology, 295(1), R264–R272.',
    doi: '10.1152/ajpregu.00875.2007',
  },
  {
    group: 'HIIT and VO2max Development',
    citation:
      'Helgerud J, Høydal K, Wang E, et al. (2007). Aerobic high-intensity intervals improve VO2max more than moderate training. Medicine & Science in Sports & Exercise, 39(4), 665–671.',
    doi: '10.1249/mss.0b013e3180304570',
  },
  {
    group: 'HIIT and VO2max Development',
    citation:
      'Seiler S (2010). What is best practice for training intensity and duration distribution in endurance athletes? International Journal of Sports Physiology and Performance, 5(3), 276–291.',
    doi: '10.1123/ijspp.5.3.276',
  },
  {
    group: 'HIIT and VO2max Development',
    citation:
      'Stöggl T, Sperlich B (2014). Polarized training has greater impact on key endurance variables than threshold, high intensity, or high volume training. Frontiers in Physiology, 5:33.',
    doi: '10.3389/fphys.2014.00033',
  },
  {
    group: 'Periodization',
    citation:
      'Issurin VB (2010). New horizons for the methodology and physiology of training periodization. Sports Medicine, 40(3), 189–206.',
    doi: '10.2165/11319770-000000000-00000',
  },
  {
    group: 'Periodization',
    citation:
      'Mølmen KS, Øfsteng SJ, Rønnestad BR (2019). Block periodization of endurance training – a systematic review and meta-analysis. Open Access Journal of Sports Medicine, 10, 145–160.',
    doi: '10.2147/oajsm.s180408',
  },
  {
    group: 'Periodization',
    citation:
      'Rønnestad BR, Hansen J, Ellefsen S (2014). Block periodization of high-intensity aerobic intervals provides superior training effects in trained cyclists. Scandinavian Journal of Medicine & Science in Sports, 24(1), 34–42.',
    doi: '10.1111/j.1600-0838.2012.01485.x',
  },
  {
    group: 'Load Progression and Injury',
    citation:
      'Buist I, Bredeweg SW, van Mechelen W, Lemmink KA, Pepping GJ, Diercks RL (2008). No effect of a graded training program on the number of running-related injuries in novice runners: a randomized controlled trial. American Journal of Sports Medicine, 36(1), 33–39.',
    doi: '10.1177/0363546507307505',
  },
  {
    group: 'Load Progression and Injury',
    citation:
      'Impellizzeri FM, Tenan MS, Kempton T, Novak A, Coutts AJ (2020). Acute:Chronic Workload Ratio: conceptual issues and fundamental pitfalls. International Journal of Sports Physiology and Performance, 15(6), 907–913.',
    doi: '10.1123/ijspp.2019-0864',
  },
  {
    group: 'Load Progression and Injury',
    citation:
      'Nielsen RØ, Parner ET, Nohr EA, Sørensen H, Lind M, Rasmussen S (2014). Excessive progression in weekly running distance and risk of running-related injuries: an association which varies according to type of injury. Journal of Orthopaedic & Sports Physical Therapy, 44(10), 739–747.',
    doi: '10.2519/jospt.2014.5164',
  },
  {
    group: 'Illness and Overreaching',
    citation:
      'Meeusen R, Duclos M, Foster C, et al. (2013). Prevention, diagnosis, and treatment of the overtraining syndrome: joint consensus statement of the European College of Sport Science and the American College of Sports Medicine. Medicine & Science in Sports & Exercise, 45(1), 186–205.',
    doi: '10.1249/MSS.0b013e318279a10a',
  },
  {
    group: 'Illness and Overreaching',
    citation:
      'Putukian M, McGrew CA, Benjamin HJ, et al. (2023). American Medical Society for Sports Medicine position statement: mononucleosis and athletic participation. Clinical Journal of Sport Medicine.',
    doi: '10.1097/jsm.0000000000001161',
  },
  {
    group: 'Illness and Overreaching',
    citation:
      'Roete AJ, Elferink-Gemser MT, Otter RTA, Stoter IK, Lamberts RP (2021). A systematic review on markers of functional overreaching in endurance athletes. International Journal of Sports Physiology and Performance, 16(8), 1065–1073.',
    doi: '10.1123/ijspp.2021-0024',
  },
  {
    group: 'Illness and Overreaching',
    citation:
      'Schwellnus M, Soligard T, Alonso JM, et al. (2016). How much is too much? (Part 2) International Olympic Committee consensus statement on load in sport and risk of illness. British Journal of Sports Medicine, 50(17), 1043–1052.',
    doi: '10.1136/bjsports-2016-096572',
  },
  {
    group: 'Illness and Overreaching',
    citation:
      'Schwellnus M, Adami PE, Bougault V, et al. (2022). International Olympic Committee (IOC) consensus statement on acute respiratory illness in athletes part 1: acute respiratory infections. British Journal of Sports Medicine, 56(19), 1066–1088.',
    doi: '10.1136/bjsports-2022-105759',
  },
  {
    group: 'Illness and Overreaching',
    citation:
      "Snyders C, Pyne DB, Sewry N, Hull JH, Kaulback K, Schwellnus M (2022). Acute respiratory illness and return to sport: a systematic review and meta-analysis by a subgroup of the IOC consensus on 'acute respiratory illness in the athlete'. British Journal of Sports Medicine, 56(4), 223–231.",
    doi: '10.1136/bjsports-2021-104719',
  },
  {
    group: 'Illness and Overreaching',
    citation:
      'Spiering BA, Weakley J, Mujika I (2023). Effects of bed rest on physical performance in athletes: a systematic and narrative review. Sports Medicine, 53(11), 2135–2146.',
    doi: '10.1007/s40279-023-01889-y',
  },
  {
    group: 'Warning Signs and Medical Clearance',
    citation:
      'Pelliccia A, Sharma S, Gati S, et al. (2021). 2020 ESC Guidelines on sports cardiology and exercise in patients with cardiovascular disease. European Heart Journal, 42(1), 17–96.',
    doi: '10.1093/eurheartj/ehaa605',
  },
  {
    group: 'Warning Signs and Medical Clearance',
    citation:
      'Phelan D, Kim JH, Elliott MD, et al. (2020). Screening of potential cardiac involvement in competitive athletes recovering from COVID-19: an expert consensus statement. JACC: Cardiovascular Imaging, 13(12), 2635–2652.',
    doi: '10.1016/j.jcmg.2020.10.005',
  },
  {
    group: 'Warning Signs and Medical Clearance',
    citation:
      "Riebe D, Franklin BA, Thompson PD, et al. (2015). Updating ACSM's recommendations for exercise preparticipation health screening. Medicine & Science in Sports & Exercise, 47(11), 2473–2479.",
    doi: '10.1249/MSS.0000000000000664',
  },
  {
    group: 'Nutrition and Fuelling',
    citation:
      'Burke LM, van Loon LJC, Hawley JA (2017). Postexercise muscle glycogen resynthesis in humans. Journal of Applied Physiology, 122(5), 1055–1067.',
    doi: '10.1152/japplphysiol.00860.2016',
  },
  {
    group: 'Nutrition and Fuelling',
    citation:
      'Graham TE (2001). Caffeine and exercise: metabolism, endurance and performance. Sports Medicine, 31(11), 785–807.',
    doi: '10.2165/00007256-200131110-00002',
  },
  {
    group: 'Nutrition and Fuelling',
    citation:
      'Ivy JL, Katz AL, Cutler CL, Sherman WM, Coyle EF (1988). Muscle glycogen synthesis after exercise: effect of time of carbohydrate ingestion. Journal of Applied Physiology, 64(4), 1480–1485.',
    doi: '10.1152/jappl.1988.64.4.1480',
  },
  {
    group: 'Nutrition and Fuelling',
    citation:
      'Jeukendrup AE (2010). Carbohydrate and exercise performance: the role of multiple transportable carbohydrates. Current Opinion in Clinical Nutrition & Metabolic Care, 13(4), 452–457.',
    doi: '10.1097/MCO.0b013e328339de9f',
  },
  {
    group: 'Nutrition and Fuelling',
    citation:
      'Res PT, Groen B, Pennings B, et al. (2012). Protein ingestion before sleep improves postexercise overnight recovery. Medicine & Science in Sports & Exercise, 44(8), 1560–1569.',
    doi: '10.1249/MSS.0b013e31824cc363',
  },
  {
    group: 'Nutrition and Fuelling',
    citation:
      'Thomas DT, Erdman KA, Burke LM (2016). American College of Sports Medicine Joint Position Statement: Nutrition and Athletic Performance. Medicine & Science in Sports & Exercise, 48(3), 543–568.',
    doi: '10.1249/MSS.0000000000000852',
  },
  {
    group: 'Recovery',
    citation:
      'Roberts LA, Raastad T, Markworth JF, et al. (2015). Post-exercise cold water immersion attenuates acute anabolic signalling and long-term adaptations in muscle to strength training. Journal of Physiology, 593(18), 4285–4301.',
    doi: '10.1113/JP270570',
  },
  {
    group: 'Sleep and Athletic Performance',
    citation:
      'Mah CD, Mah KE, Kezirian EJ, Dement WC (2011). The effects of sleep extension on the athletic performance of collegiate basketball players. Sleep, 34(7), 943–950.',
    doi: '10.5665/SLEEP.1132',
  },
  {
    group: 'Sleep and Athletic Performance',
    citation:
      'Milewski MD, Skaggs DL, Bishop GA, et al. (2014). Chronic lack of sleep is associated with increased sports injuries in adolescent athletes. Journal of Pediatric Orthopaedics, 34(2), 129–133.',
    doi: '10.1097/BPO.0000000000000151',
  },
  {
    group: 'Sleep and Athletic Performance',
    citation:
      'Van Cauter E, Leproult R, Plat L (2000). Age-related changes in slow wave sleep and REM sleep and relationship with growth hormone and cortisol levels in healthy men. JAMA, 284(7), 861–868.',
    doi: '10.1001/jama.284.7.861',
  },
  {
    group: 'Sleep and Athletic Performance',
    citation: 'Walker M (2017). Why We Sleep: Unlocking the Power of Sleep and Dreams. Scribner.',
    isbn: '978-1-5011-4431-8',
  },
  {
    group: 'Strength Training for Endurance',
    citation:
      'Berryman N, Mujika I, Arvisais D, Roubeix M, Binet C, Bosquet L (2018). Strength training for middle- and long-distance performance: a meta-analysis. International Journal of Sports Physiology and Performance, 13(1), 57–63.',
    doi: '10.1123/ijspp.2017-0032',
  },
  {
    group: 'Strength Training for Endurance',
    citation:
      'Rønnestad BR, Mujika I (2014). Optimizing strength training for running and cycling endurance performance: a review. Scandinavian Journal of Medicine & Science in Sports, 24(4), 603–612.',
    doi: '10.1111/sms.12104',
  },
  {
    group: 'Strength Training for Endurance',
    citation:
      'Wilson JM, Marin PJ, Rhea MR, et al. (2012). Concurrent training: a meta-analysis examining interference of aerobic and resistance exercises. Journal of Strength and Conditioning Research, 26(8), 2293–2307.',
    doi: '10.1519/JSC.0b013e31823a3e2d',
  },
  {
    group: 'Tapering and Peaking',
    citation:
      'Bosquet L, Montpetit J, Arvisais D, Mujika I (2007). Effects of tapering on performance: a meta-analysis. Medicine & Science in Sports & Exercise, 39(8), 1358–1365.',
    doi: '10.1249/mss.0b013e31806010e0',
  },
  {
    group: 'Tapering and Peaking',
    citation:
      'Mujika I, Padilla S (2003). Scientific bases for precompetition tapering strategies. Medicine & Science in Sports & Exercise, 35(7), 1182–1187.',
    doi: '10.1249/01.MSS.0000074448.73931.11',
  },
  {
    group: 'Tapering and Peaking',
    citation:
      'Wang Z, Wang YT, Gao W, Zhong Y (2023). Effects of tapering on performance in endurance athletes: a systematic review and meta-analysis. PLoS One, 18(5), e0282838.',
    doi: '10.1371/journal.pone.0282838',
  },
  {
    group: 'Durability and Fatigue Resistance',
    citation: 'Allen H, Coggan AR, McGregor S (2019). Training and Racing with a Power Meter (3rd ed.). VeloPress.',
    isbn: '978-1-937715-93-9',
  },
  {
    group: 'Durability and Fatigue Resistance',
    citation:
      'Barsumyan A, Soost C, Shyla R, Graw JA, Bliemel C, Burchard R (2025). Durability as an independent parameter of endurance performance in cycling. BMC Sports Science, Medicine & Rehabilitation, 17(1), 192.',
    doi: '10.1186/s13102-025-01238-8',
  },
  {
    group: 'Durability and Fatigue Resistance',
    citation:
      'Coyle EF, González-Alonso J (2001). Cardiovascular drift during prolonged exercise: new perspectives. Exercise and Sport Sciences Reviews, 29(2), 88–92.',
    doi: '10.1097/00003677-200104000-00009',
  },
  {
    group: 'Durability and Fatigue Resistance',
    citation:
      'Gillinov S, Etiwy M, Wang R, Blackburn G, Phelan D, Gillinov AM, Houghtaling P, Javadikasgari H, Desai MY (2017). Variable accuracy of wearable heart rate monitors during aerobic exercise. Medicine & Science in Sports & Exercise, 49(8), 1697–1703.',
    doi: '10.1249/MSS.0000000000001284',
  },
  {
    group: 'Durability and Fatigue Resistance',
    citation:
      "Maunder E, Seiler S, Mildenhall MJ, Kilding AE, Plews DJ (2021). The Importance of 'Durability' in the Physiological Profiling of Endurance Athletes. Sports Medicine, 51(8), 1619–1628.",
    doi: '10.1007/s40279-021-01459-0',
  },
  {
    group: 'Durability and Fatigue Resistance',
    citation:
      'Ørtenblad N, Zachariassen M, Nielsen J, Gejl KD (2024). Substrate utilization and durability during prolonged intermittent exercise in elite road cyclists. European Journal of Applied Physiology, 124(7), 2193–2205.',
    doi: '10.1007/s00421-024-05437-y',
  },
  {
    group: 'Threshold Development',
    citation:
      'Beneke R (2003). Methodological aspects of maximal lactate steady state — implications for performance testing. European Journal of Applied Physiology, 89(1), 95–99.',
    doi: '10.1007/s00421-002-0783-1',
  },
  {
    group: 'Threshold Development',
    citation:
      'Coyle EF, Coggan AR, Hopper MK, Walters TJ (1988). Determinants of endurance in well-trained cyclists. Journal of Applied Physiology, 64(6), 2622–2630.',
    doi: '10.1152/jappl.1988.64.6.2622',
  },
  {
    group: 'Threshold Development',
    citation:
      'Faude O, Kindermann W, Meyer T (2009). Lactate threshold concepts: how valid are they? Sports Medicine, 39(6), 469–490.',
    doi: '10.2165/00007256-200939060-00003',
  },
  {
    group: 'Threshold Development',
    citation:
      "Jones AM, Burnley M, Black MI, Poole DC, Vanhatalo A (2019). The maximal metabolic steady state: redefining the 'gold standard'. Physiological Reports, 7(10), e14098.",
    doi: '10.14814/phy2.14098',
  },
]
