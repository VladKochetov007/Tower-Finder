Hi Johnny, please create 4 tickets in ClickUp for the radar map work. Jehan knows the context.

1. More radar coverage in metro areas — Done (not deployed yet)
I added denser radar coverage to 5 metro areas: Dallas, Chicago, Atlanta, Denver, and Kansas City. Each city now has a ring of receivers around the airport, so we get much better multi-node coverage there. Not on testmap yet

2. Several detections for one plane — To do
This started after I improved the coverage in the metros. Sometimes one real plane shows several detection dots moving in parallel instead of one. I am still looking into why it happens

3. Dots that jump back and forth — In progress
Some dots move forward and then jump back, over and over. It happens with the blue dot and the purple dot. I have changes that should help, but they are not deployed yet, so I cannot confirm them

4. Detection zone borders cross themselves — Done
The outer borders of the green detection zone cross over each other. You can also see this on the current testmap. This was a simple fix and it is done. I'll commit it today
