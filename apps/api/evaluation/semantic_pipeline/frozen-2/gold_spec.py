"""Second held-out set: sentence-level gold written before any semantic run on these captures.

Same labels as the first set. A sentence that reports what someone said is labeled by its content:
another page quoting the same person confirms the quote, not the content, so it is ambiguous.
Syndicated copies of the reported article (komonews.com, arynews.tv) are contributions on purpose
and are never designated evidence.
"""

FBI = "https://www.fbi.gov/news/press-releases/fbi-releases-2025-reported-crimes-in-the-nation-statistics"
AP = "https://gmg-wdiv-prod.cdn.arcpublishing.com/news/politics/2026/08/14/homicides-dropped-181-in-2025-to-the-lowest-rate-since-1956-fbi-says/"
CCJ = "https://counciloncj.org/crime-trends-in-u-s-cities-year-end-2025-update/"
DESNZ = "https://www.gov.uk/government/statistics/provisional-uk-greenhouse-gas-emissions-statistics-2025/2025-uk-greenhouse-gas-emissions-provisional-figures-statistical-release"
BMA = "https://www.bma.org.uk/advice-and-support/nhs-delivery-and-workforce/pressures/nhs-backlog-data-analysis"

FBI_93 = (FBI, "Following the May announcement that violent crime decreased 9.3% from 2024 to 2025")
FBI_1936 = (FBI, "2024 to 2025 marked the largest year-to-year decline in violent crime rates since FBI estimations began in 1936")
FBI_TIED = (FBI, "The 2025 murder rate of 4.1 per 100,000 inhabitants is tied with 1955 and 1956 for the lowest murder rate.")
AP_TIED = (AP, "That rate is tied with 1955 and 1956, according to Friday's report, as the lowest rate since 1900.")
DESNZ_TOTAL = (DESNZ, "In 2025, total UK net territorial greenhouse gas emissions are provisionally estimated to be 367 million tonnes of carbon dioxide equivalent (MtCO2e), a decrease of 2% (7 MtCO2e) from 2024 and 54% (424 MtCO2e) from 1990.")
DESNZ_INDUSTRY = (DESNZ, "Industry sector emissions decreased by 12% (5 MtCO2e), largely due to blast furnace closures in the iron and steel industry and decreased gas use across industries.")

SPEC = {
    "crime-sinclair": {
        "domain": "crime statistics (US)",
        "contributions": ["komo-factcheck-copy"],
        "default_label": None,
        "claims": [
            ("Violent crime in the United States fell by 9.3% in 2025, the largest one-year decline since the FBI began estimating national crime trends in 1936.", 0, "supports",
             [FBI_93, FBI_1936, (AP, "which also showed overall violent crime dropped 9.3% last year")], ""),
            ("The murder rate fell even more sharply, dropping 18.1% to 4.1 killings per 100,000 people.", 0, "ambiguous", [], "18.1% is the fall in offenses, not in the rate"),
            ("The murder rate fell even more sharply, dropping 18.1% to 4.1 killings per 100,000 people.", 1, "ambiguous", [], "photo caption repeats it"),
            ("That rate is tied with 1955 and 1956 for the lowest murder rate in the FBI's national series.", 0, "supports", [FBI_TIED, AP_TIED], ""),
            ("That rate is tied with 1955 and 1956 for the lowest murder rate in the FBI's national series.", 1, "supports", [FBI_TIED, AP_TIED], "photo caption repeats it"),
            ("Those numbers have become a talking point for Republicans crediting President Donald Trump's administration and its law-enforcement policies for the decline.", 0, "ambiguous", [], "AP: many Republicans tout the drop"),
            ("But the timeline matters: the decline in violent crime and homicide began before Trump returned to office in January 2025.", 0, "supports",
             [(AP, "Experts note that national violent crime rates have been declining since 2022"), (CCJ, "saw declines begin in 2022")], ""),
            ("The FBI's latest data show violent crime fell from a rate of 362.9 offenses per 100,000 people in 2024 to 327.6 in 2025.", 0, "insufficient", [], "no captured page gives the rates"),
            ("Homicides increased sharply during the pandemic in 2020, remained elevated in 2021, and then began declining in 2022.", 0, "ambiguous", [], "2020 and 2022 are in AP and CCJ, 2021 is not"),
            ("The Council on Criminal Justice found that homicides in its sample of large U.S. cities fell 17% from 2023 to 2024, before the 2025 decline.", 0, "insufficient", [], "the captured CCJ report's 17% is 2019 to 2024 for high-homicide cities; neither label is right"),
            ("In 2025, homicides in the cities providing data to CCJ fell another 21% from the previous year.", 0, "supports",
             [(CCJ, "the rate of reported homicides was 21% lower in 2025 than in 2024 in the 35 study cities providing data for that crime"), (CCJ, "The average reported homicide rate last year was 21% lower than in 2024")], ""),
            ("That means the 2025 numbers represent a continuation — and acceleration — of a trend that was already in progress.", 0, "ambiguous", [], "interpretive"),
            ("According to the FBI, murder and non-negligent manslaughter fell 18.1% in 2025.", 0, "supports",
             [(FBI, "Murder and nonnegligent manslaughter offenses decreased an estimated 18.1%."), (AP, "The report showed murder and nonnegligent manslaughter decreased 18.1% between 2024 and 2025")], ""),
            ("Robbery declined 18.5%, rape fell 7.6% and aggravated assault declined 7.2%.", 0, "supports",
             [(FBI, "Rape offenses decreased an estimated 7.6%."), (FBI, "Aggravated assault figures decreased an estimated 7.2%."), (FBI, "Robbery offenses decreased an estimated 18.5%.")], ""),
            ("Property crime also fell by an estimated 12.4%.", 0, "supports", [(AP, "while overall property crime declined by 12.4% during the same period")], ""),
            ("Motor vehicle theft declined 22.7%, while burglary fell 15.8% and larceny-theft declined 9.8%.", 0, "ambiguous", [], "only motor vehicle theft ('almost 23%') is in the captured pages"),
            ("The Council on Criminal Justice found similar declines in its analysis of 40 large cities.", 0, "ambiguous", [], "vague comparison"),
            ("But not every category moved in the same direction: Drug offenses increased 7% in the cities studied, while sexual assault was essentially unchanged.", 0, "supports",
             [(CCJ, "Drug crimes were the only offense category that increased (+7%); sexual assault remained even.")], ""),
            ("Researchers have not identified one definitive explanation for the recent drop in crime.", 0, "supports",
             [(CCJ, "identifying decisive factors with certainty is challenging"), (CCJ, "Without rigorous evidence, it is not possible to confidently pinpoint the factors fueling the drop in homicide.")], ""),
            ("The Council on Criminal Justice says possible influences include changes in criminal justice policy and practice, shifts in people's routines and social behavior, economic conditions, technology use and local violence-prevention efforts.", 0, "supports",
             [(CCJ, "researchers and practitioners have pointed to a range of possible influences, including changes in criminal justice policy and practice, shifts in people’s routine activities and social behavior, economic conditions, technology use, and local violence prevention efforts")], ""),
            ("The organization cautions that identifying which factors are decisive is difficult because multiple changes are happening at the same time.", 0, "supports",
             [(CCJ, "Multiple developments could explain the rapid rise and subsequent fall of homicide rates over the past several years, but identifying decisive factors with certainty is challenging.")], ""),
            ("Adam Gelb, president and CEO of the Council on Criminal Justice, told The Associated Press that homicide rates are falling in cities with very different public-safety strategies, economic conditions and political leadership.", 0, "ambiguous", [], "reported speech; AP confirms the quote, not the content"),
            ("He said that makes it difficult to assign credit to one leader, party, policy or program before the evidence is available.", 0, "ambiguous", [], "reported speech"),
            ("It means the national data alone cannot establish how much of the decline can be attributed to any particular administration or policy.", 0, "ambiguous", [], "interpretive"),
            ("U.S. President Donald Trump shows crime statistics as he delivers remarks during a press conference in the James S. Brady Press Briefing Room of the White House August 11, 2025 in Washington, DC.", 0, "insufficient", [], "photo caption"),
            ("Metro Transit Police arrested and charged an 18-year-old Maryland man after a juvenile was shot on a train near the Benning Road station.", 0, "insufficient", [], "sidebar"),
            ("Fairfax County police officers are at the scene of a single-vehicle crash in Centreville.", 0, "insufficient", [], "sidebar"),
        ],
    },
    "emissions-gbaf": {
        "domain": "greenhouse gas emissions (UK)",
        "contributions": ["desnz-provisional-2025", "arynews-reuters-copy"],
        "default_label": None,
        "claims": [
            ("LONDON, April 2 (Reuters) - Britain's greenhouse gas emissions fell by 2% last year, provisional government data showed on Thursday, as emissions from industry fell.", 0, "supports", [DESNZ_TOTAL, DESNZ_INDUSTRY], ""),
            ("Britain has a target to reach net zero emissions by 2050, which will require a huge increase in renewable electricity and a switch to cleaner electric vehicles.", 0, "insufficient", [], ""),
            ("Total greenhouse gas emissions were estimated at 367 million metric tons of carbon dioxide equivalent in 2025, down 7 million tons from 2024, the Department for Energy Security and Net Zero said.", 0, "supports", [DESNZ_TOTAL], ""),
            ("The industrial sector saw the largest drop, with emissions down 12% due to blast furnace closures in the iron and steel sectors which led to lower gas use, DESNZ said.", 0, "supports", [DESNZ_INDUSTRY], ""),
            ("Last year also saw the first year there was no coal-fired power generation in Britain in more than 140 years after the last plant closed in September 2024.", 0, "ambiguous", [], "DESNZ gives zero coal emissions and the September 2024 closure, not the 140 years"),
            ("Electricity sector emissions were down 1%.", 0, "supports", [(DESNZ, "Emissions from the electricity supply sector fell by 1% (0.3 MtCO2e)")], ""),
            ("Emissions in the transport sector however rose 2% due to an increase in petrol and diesel use.", 0, "supports",
             [(DESNZ, "Domestic transport sector emissions increased by 2% (3 MtCO2e), largely due to increased petrol and diesel use in road transport.")], ""),
            ("The data means Britain's greenhouse gas emissions have fallen around 54% from 1990 levels.", 0, "supports", [DESNZ_TOTAL, (DESNZ, "Between 1990 and 2025, emissions decreased by 54%.")], ""),
            ("As part of efforts to meet the net zero goal, Britain set an interim target to cut greenhouse gases by 81% by 2035.", 0, "insufficient", [], "DESNZ mentions a 2035 target but not 81%"),
            ("The 2% reduction in 2025 brings emissions down to approximately 367 MtCO₂e, improving on the 371 MtCO₂e reported in 2024’s provisional figures (carbonbrief.org).", 0, "ambiguous", [], "371 is the earlier provisional 2024 estimate; contradiction would be wrong"),
            ("Carbon Brief’s independent analysis suggests an even larger 2.4% decline to 364 MtCO₂e—the lowest since 1872—highlighting steep cuts in coal and gas use, aided by record temperatures and higher prices (carbonbrief.org).", 0, "insufficient", [], "Carbon Brief returned 403"),
            ("The UK’s emissions are now about 54% below 1990 levels, underscoring its leadership in decoupling economic growth from emissions (carbonbrief.org).", 0, "ambiguous", [], "figure supported, framing is opinion"),
            ("Britain's greenhouse gas emissions fell by 2% in 2025, according to provisional government data.", 0, "supports", [DESNZ_TOTAL], "FAQ"),
            ("Total greenhouse gas emissions in the UK for 2025 were estimated at 367 million metric tons of carbon dioxide equivalent.", 0, "supports", [DESNZ_TOTAL], "FAQ"),
            ("The reduction was primarily driven by a fall in emissions from industry.", 0, "supports",
             [DESNZ_INDUSTRY, (DESNZ, "Decreased blast furnace use in the industry sector and decreased coal use in the electricity supply sector caused the largest emissions reductions in 2025.")], "FAQ"),
            ("Greenhouse gas emissions fell by 7 million tons compared to 2024.", 0, "supports", [DESNZ_TOTAL], "FAQ"),
            ("Volvo Cars September-November sales volumes down 17% year-on-year", 0, "insufficient", [], "related-articles list"),
            ("SAP considers at least 10,000 job cuts in AI restructuring, Bloomberg reports", 0, "insufficient", [], "related-articles list"),
        ],
    },
    "nhs-lbc": {
        "domain": "hospital waiting times (England)",
        "contributions": ["bma-backlog", "nhs-govuk-aug26"],
        "default_label": None,
        "claims": [
            ("NHS waiting list hits 7.37million despite record treatment levels as ‘corridor care’ soars and winter crisis looms", 0, "insufficient", [], "headline; August figure, BMA gives September"),
            ("An estimated 7.37 million treatments were waiting to be carried out at the end of August, relating to 6.24 million patients, according to new NHS figures.", 0, "insufficient", [], "BMA gives September (7.38 million); contradiction would be wrong"),
            ("This is up from 7.33 million treatments and 6.21 million patients at the end of July.", 0, "insufficient", [], ""),
            ("The numbers are the highest since October 2025, when the list stood at 7.40 million treatments and 6.24 million patients.", 0, "insufficient", [], "subtitle"),
            ("The numbers are the highest since October 2025, when the list stood at 7.40 million treatments and 6.24 million patients.", 1, "insufficient", [], ""),
            ("An estimated 113,339 people had been waiting more than a year to start routine treatment at the end of August, up from 111,379 people at the end of July.", 0, "ambiguous", [], "BMA: around 113,000 the previous month"),
            ("The Government has pledged that 92% of patients in England will begin treatment within 18 weeks by the end of the current Parliament in 2029.", 0, "supports",
             [(BMA, "The Government has prioritised reducing elective care waiting lists and pledged to restore the 92% constitutional standard by March 2029.")], ""),
            ("Currently, around 65% are treated within this timeframe.", 0, "insufficient", [], "BMA's 65% is a target for March 2026, not current performance"),
            ("NHS England said a record 4.7 million (4,738,824) planned treatments, procedures and appointments occurred across June, July and August – more than in any previous summer.", 0, "insufficient", [], ""),
            ("The new data found that 74.4% of patients in England were seen within four hours in A&Es last month, down from 75.0% in August.", 0, "ambiguous", [], "BMA gives 74.4% for September, not August"),
            ("The number of people waiting more than 12 hours in A&E departments in England from a decision to admit to actually being admitted – so-called “corridor care” – stood at 50,582 in September, up from 44,951 in August.", 0, "ambiguous", [], "BMA: approximately 51,000 in September"),
            ("The number waiting at least four hours from the decision to admit to admission also rose, standing at 129,199 in September, up from 118,550 in August.", 0, "insufficient", [], ""),
            ("An average of 3,310 patients in England received corridor care each day in September, with 2,549 in A&E departments and 761 in other hospital areas, NHS figures show.", 0, "ambiguous", [], "BMA gives 2,549 for September and 760 for August; contradiction would be wrong"),
            ("This is up from an average of 2,865 per day in August, made up of 2,297 in emergency departments and 568 in other areas.", 0, "ambiguous", [], "BMA's August figure for other areas (760) is garbled; contradiction would be wrong"),
            ("NHS England said September was the busiest ever for patients attending A&E ( with 2.44m attendances), while ambulance callouts were also high.", 0, "ambiguous", [], "BMA gives 2.44 million for September, not the record"),
            ("Health Secretary, Yvette Cooper said: “Our NHS is dealing with summer pressures now as well as winter pressures.", 0, "insufficient", [], "quote"),
            ("NHS waiting lists have continued to rise, with more than 120,000 added since the start of this year through to August.", 0, "insufficient", [], "inside a quote"),
            ("Enjoy your favourite LBC shows with ad-free Catch Up, weekly competition entries and an exclusive newsletter.", 0, "insufficient", [], "page furniture"),
        ],
    },
}
