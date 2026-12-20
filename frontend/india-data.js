/* KisanOne — All-India States, Union Territories & Agricultural Centers
 * Covers all 28 states and 8 union territories so farmers anywhere in India
 * can register their actual farm location and receive nearby suggestions.
 */
(function (global) {
  "use strict";

  const INDIA_STATES = [
    { name: "Andhra Pradesh", lat: 15.91, lng: 79.74, cities: ["Guntur", "Vijayawada", "Kurnool", "Anantapur", "Tirupati"] },
    { name: "Arunachal Pradesh", lat: 28.22, lng: 94.73, cities: ["Itanagar", "Pasighat", "Tawang", "Ziro"] },
    { name: "Assam", lat: 26.20, lng: 92.94, cities: ["Guwahati", "Jorhat", "Dibrugarh", "Nagaon", "Silchar"] },
    { name: "Bihar", lat: 25.10, lng: 85.31, cities: ["Patna", "Muzaffarpur", "Gaya", "Bhagalpur", "Darbhanga", "Nalanda"] },
    { name: "Chhattisgarh", lat: 21.28, lng: 81.87, cities: ["Raipur", "Bilaspur", "Durg", "Korba", "Rajnandgaon"] },
    { name: "Goa", lat: 15.30, lng: 74.12, cities: ["Panaji", "Margao", "Mapusa", "Ponda"] },
    { name: "Gujarat", lat: 22.26, lng: 71.19, cities: ["Ahmedabad", "Rajkot", "Surat", "Anand", "Mehsana", "Junagadh"] },
    { name: "Haryana", lat: 29.06, lng: 76.09, cities: ["Karnal", "Hisar", "Ambala", "Rohtak", "Sirsa", "Kurukshetra"] },
    { name: "Himachal Pradesh", lat: 31.10, lng: 77.17, cities: ["Shimla", "Kangra", "Mandi", "Solan", "Kullu"] },
    { name: "Jharkhand", lat: 23.61, lng: 85.28, cities: ["Ranchi", "Hazaribagh", "Dhanbad", "Jamshedpur", "Bokaro"] },
    { name: "Karnataka", lat: 15.32, lng: 75.71, cities: ["Bengaluru", "Mysuru", "Belagavi", "Hubballi", "Hassan", "Mandya"] },
    { name: "Kerala", lat: 10.85, lng: 76.27, cities: ["Thrissur", "Palakkad", "Wayanad", "Idukki", "Kottayam"] },
    { name: "Madhya Pradesh", lat: 22.97, lng: 78.66, cities: ["Indore", "Bhopal", "Jabalpur", "Ujjain", "Gwalior", "Sagar"] },
    { name: "Maharashtra", lat: 19.75, lng: 75.71, cities: ["Nashik", "Pune", "Nagpur", "Kolhapur", "Aurangabad", "Satara"] },
    { name: "Manipur", lat: 24.66, lng: 93.91, cities: ["Imphal", "Thoubal", "Bishnupur"] },
    { name: "Meghalaya", lat: 25.47, lng: 91.37, cities: ["Shillong", "Tura", "Jowai"] },
    { name: "Mizoram", lat: 23.16, lng: 92.94, cities: ["Aizawl", "Lunglei", "Champhai"] },
    { name: "Nagaland", lat: 26.16, lng: 94.56, cities: ["Kohima", "Dimapur", "Mokokchung"] },
    { name: "Odisha", lat: 20.95, lng: 85.10, cities: ["Bhubaneswar", "Cuttack", "Sambalpur", "Berhampur", "Puri"] },
    { name: "Punjab", lat: 31.15, lng: 75.34, cities: ["Ludhiana", "Amritsar", "Jalandhar", "Patiala", "Bathinda", "Moga"] },
    { name: "Rajasthan", lat: 27.02, lng: 74.22, cities: ["Jaipur", "Alwar", "Kota", "Bharatpur", "Sikar", "Udaipur", "Jodhpur"] },
    { name: "Sikkim", lat: 27.53, lng: 88.51, cities: ["Gangtok", "Namchi", "Gyalshing"] },
    { name: "Tamil Nadu", lat: 11.13, lng: 78.66, cities: ["Coimbatore", "Thanjavur", "Madurai", "Salem", "Erode", "Ooty"] },
    { name: "Telangana", lat: 18.11, lng: 79.02, cities: ["Hyderabad", "Warangal", "Nizamabad", "Karimnagar", "Khammam"] },
    { name: "Tripura", lat: 23.94, lng: 91.99, cities: ["Agartala", "Udaipur", "Dharmanagar"] },
    { name: "Uttar Pradesh", lat: 26.85, lng: 80.95, cities: ["Lucknow", "Agra", "Varanasi", "Prayagraj", "Kanpur", "Meerut", "Bareilly", "Gorakhpur", "Aligarh", "Mathura"] },
    { name: "Uttarakhand", lat: 30.07, lng: 79.02, cities: ["Dehradun", "Udham Singh Nagar", "Nainital", "Haridwar", "Haldwani"] },
    { name: "West Bengal", lat: 22.99, lng: 87.86, cities: ["Hooghly", "Bardhaman", "Nadia", "Siliguri", "Midnapore", "Murshidabad"] },
    { name: "Andaman and Nicobar Islands", lat: 11.74, lng: 92.66, cities: ["Sri Vijaya Puram", "Diglipur"] },
    { name: "Chandigarh", lat: 30.73, lng: 76.78, cities: ["Chandigarh"] },
    { name: "Dadra and Nagar Haveli and Daman and Diu", lat: 20.18, lng: 73.02, cities: ["Silvassa", "Daman", "Diu"] },
    { name: "Delhi", lat: 28.70, lng: 77.10, cities: ["New Delhi", "Najafgarh", "Narela", "Alipur"] },
    { name: "Jammu and Kashmir", lat: 33.78, lng: 76.58, cities: ["Srinagar", "Jammu", "Anantnag", "Baramulla", "Pulwama"] },
    { name: "Ladakh", lat: 34.15, lng: 77.58, cities: ["Leh", "Kargil"] },
    { name: "Lakshadweep", lat: 10.57, lng: 72.64, cities: ["Kavaratti"] },
    { name: "Puducherry", lat: 11.94, lng: 79.81, cities: ["Puducherry", "Karaikal"] },
  ];

  function getState(name) {
    const target = String(name || "").trim().toLowerCase();
    return INDIA_STATES.find((s) => s.name.toLowerCase() === target) || null;
  }

  function getStateCenter(name) {
    const st = getState(name);
    if (st) return { lat: st.lat, lng: st.lng, zoom: 7 };
    return { lat: 22.5937, lng: 78.9629, zoom: 5 };
  }

  function getCitiesForState(name) {
    const st = getState(name);
    return st ? st.cities : [];
  }

  function getRecommendedLocations(stateName, cityName, villageName) {
    const recs = [];
    const st = getState(stateName);
    if (villageName) {
      recs.push({
        label: [villageName, cityName, stateName].filter(Boolean).join(", "),
        village: villageName,
        district: cityName || "",
        state: stateName || "",
        hint: "Your saved village",
      });
    }
    if (cityName && cityName.toLowerCase() !== String(villageName || "").toLowerCase()) {
      recs.push({
        label: [cityName, stateName].filter(Boolean).join(", "),
        village: cityName,
        district: cityName,
        state: stateName || "",
        hint: "Your city / district",
      });
    }
    if (st) {
      st.cities.slice(0, 4).forEach((c) => {
        if (c.toLowerCase() !== String(cityName || "").toLowerCase()) {
          recs.push({
            label: `${c}, ${st.name}`,
            village: c,
            district: c,
            state: st.name,
            hint: `Nearby in ${st.name}`,
          });
        }
      });
    }
    return recs;
  }

  global.KisanIndia = {
    STATES: INDIA_STATES,
    getState,
    getStateCenter,
    getCitiesForState,
    getRecommendedLocations,
  };
})(window);
