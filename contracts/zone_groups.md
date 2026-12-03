# Zone groups

Written by `etl/nightlife_zones.py`. The batch job reads the same groups from `data/gold/nightlife_zones`.

## Rule and thresholds

- **Nightlife (bar-heavy):** at least 102 on-premises liquor licenses (the top 15% of zones), and a share of trips from 12 am to 4 am on Saturday and Sunday above the citywide 5.65%.
- **Quieter:** at most 23 on-premises licenses (the bottom 50% of zones).
- **Neither:** everything in between.
- Airports (zones 1, 132, 138) and the unknown zones (264, 265) are in neither group.

## Inputs

- **Trip shares** come from June 2024 trips, all modes. The groups were built after the June 2024 test run, when the 2024-Q2 partition of `gold/pickup_hour_totals` held only June. The full Jan 2024 – Sep 2026 run reused them. Rerunning `etl/nightlife_zones.py` now would read every quarter in that table, so the groups could shift.
- **Licenses** are the NY State Liquor Authority active-license list, downloaded 2026-11-30. It's a current snapshot, so bars that have closed since are missing.
- **License counts:** 24,820 NYC licenses, of which 13,598 are on-premises (Additional Bar, Cabaret, Club, Food & Beverage Business, Restaurant).
- **Map matching:** 13,326 were placed in a taxi zone, 259 had no map point, and 13 fell outside every zone.

## Counts

| Group | Zones |
|---|---|
| quieter | 131 |
| neither | 112 |
| nightlife | 22 |

## Nightlife zones (22)

| Zone ID | Zone | Borough | On-premises licenses | Trips 12-4 am Sat/Sun |
|---|---|---|---|---|
| 79 | East Village | Manhattan | 452 | 16.64% |
| 148 | Lower East Side | Manhattan | 312 | 20.17% |
| 164 | Midtown South | Manhattan | 300 | 6.90% |
| 249 | West Village | Manhattan | 296 | 13.69% |
| 48 | Clinton East | Manhattan | 281 | 8.81% |
| 181 | Park Slope | Brooklyn | 257 | 5.84% |
| 234 | Union Sq | Manhattan | 219 | 5.79% |
| 7 | Astoria | Queens | 202 | 6.93% |
| 256 | Williamsburg (South Side) | Brooklyn | 197 | 11.75% |
| 255 | Williamsburg (North Side) | Brooklyn | 187 | 12.86% |
| 112 | Greenpoint | Brooklyn | 178 | 10.56% |
| 144 | Little Italy/NoLiTa | Manhattan | 171 | 11.54% |
| 114 | Greenwich Village South | Manhattan | 168 | 15.94% |
| 36 | Bushwick North | Brooklyn | 167 | 15.83% |
| 100 | Garment District | Manhattan | 142 | 5.95% |
| 129 | Jackson Heights | Queens | 136 | 6.18% |
| 50 | Clinton West | Manhattan | 135 | 6.58% |
| 80 | East Williamsburg | Brooklyn | 132 | 18.15% |
| 107 | Gramercy | Manhattan | 123 | 7.05% |
| 37 | Bushwick South | Brooklyn | 121 | 12.27% |
| 198 | Ridgewood | Queens | 120 | 8.94% |
| 145 | Long Island City/Hunters Point | Queens | 116 | 6.28% |

## Quieter zones (131)

| Borough | Zones |
|---|---|
| Bronx | 37: Allerton/Pelham Gardens (3), Bedford Park (18), Bronx Park (31), Bronxdale (32), Claremont/Bathgate (47), Co-Op City (51), Country Club (58), Crotona Park (59), Crotona Park East (60), East Concourse/Concourse Village (69), East Tremont (78), Eastchester (81), Fordham South (94), Highbridge (119), Hunts Point (126), Kingsbridge Heights (136), Longwood (147), Melrose South (159), Morrisania/Melrose (167), Mount Hope (169), Norwood (174), Parkchester (182), Pelham Bay (183), Pelham Bay Park (184), Pelham Parkway (185), Rikers Island (199), Riverdale/North Riverdale/Fieldston (200), Soundview/Bruckner (212), Soundview/Castle Hill (213), University Heights/Morris Heights (235), Van Cortlandt Park (240), Van Cortlandt Village (241), Van Nest/Morris Park (242), West Farms/Bronx River (248), Westchester Village/Unionport (250), Williamsbridge/Olinville (254), Woodlawn/Wakefield (259) |
| Brooklyn | 26: Bath Beach (11), Borough Park (26), Brighton Beach (29), Brooklyn Navy Yard (34), Brownsville (35), Canarsie (39), Columbia Street (54), Crown Heights South (62), Dyker Heights (67), East Flatbush/Farragut (71), East Flatbush/Remsen Village (72), East New York/Pennsylvania Avenue (77), Erasmus (85), Flatlands (91), Gravesend (108), Green-Wood Cemetery (111), Kensington (133), Madison (149), Marine Park/Floyd Bennett Field (154), Midwood (165), Ocean Hill (177), Ocean Parkway South (178), Prospect Park (190), South Williamsburg (217), Starrett City (222), Windsor Terrace (257) |
| Manhattan | 13: Battery Park (12), Central Park (43), Governor's Island/Ellis Island/Liberty Island (103), Governor's Island/Ellis Island/Liberty Island (104), Governor's Island/Ellis Island/Liberty Island (105), Highbridge Park (120), Inwood Hill Park (128), Lincoln Square West (143), Manhattanville (152), Marble Hill (153), Randalls Island (194), Roosevelt Island (202), Stuy Town/Peter Cooper Village (224) |
| Queens | 41: Astoria Park (8), Baisley Park (10), Bay Terrace/Fort Totten (15), Bellerose (19), Breezy Point/Fort Tilden/Riis Beach (27), Briarwood/Jamaica Hills (28), Broad Channel (30), Cambria Heights (38), College Point (53), Corona (56), Corona (57), East Elmhurst (70), East Flushing (73), Far Rockaway (86), Flushing Meadows-Corona Park (93), Forest Park/Highland Park (96), Fresh Meadows (98), Glen Oaks (101), Glendale (102), Hammels/Arverne (117), Hillcrest/Pomonok (121), Hollis (122), Jamaica Bay (2), Jamaica Estates (131), Kew Gardens (134), Kew Gardens Hills (135), Laurelton (139), Middle Village (160), Oakland Gardens (175), Ozone Park (180), Queens Village (191), Queensboro Hill (192), Queensbridge/Ravenswood (193), Rego Park (196), Rockaway Park (201), Rosedale (203), Saint Albans (205), Saint Michaels Cemetery/Woodside (207), South Jamaica (215), Springfield Gardens North (218), Springfield Gardens South (219) |
| Staten Island | 14: Arden Heights (5), Arrochar/Fort Wadsworth (6), Bloomfield/Emerson Hill (23), Eltingville/Annadale/Prince's Bay (84), Freshkills Park (99), Great Kills Park (110), Grymes Hill/Clifton (115), Heartland Village/Todt Hill (118), Mariners Harbor (156), Oakwood (176), Port Richmond (187), Rossville/Woodrow (204), West Brighton (245), Westerleigh (251) |
